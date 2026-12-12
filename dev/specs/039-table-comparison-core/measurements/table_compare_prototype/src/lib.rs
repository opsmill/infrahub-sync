//! Prototype: compare two Arrow tables of one kind, keyed by one text column.
use std::collections::HashMap;

use arrow_array::cast::AsArray;
use arrow_array::{Array, RecordBatch};
use arrow_row::{RowConverter, Rows, SortField};
use arrow_select::concat::concat_batches;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3_arrow::PyTable;

type Updates = Vec<(u32, u32, u64)>;

fn one_batch(table: PyTable) -> PyResult<RecordBatch> {
    let (batches, schema) = table.into_inner();
    concat_batches(&schema, &batches).map_err(|e| PyValueError::new_err(e.to_string()))
}

fn column_rows(batch: &RecordBatch, name: &str, converter: &RowConverter) -> Result<Rows, String> {
    let column = batch.column_by_name(name).ok_or_else(|| format!("no column {name}"))?;
    converter.convert_columns(&[column.clone()]).map_err(|e| e.to_string())
}

fn compare_batches(
    source: &RecordBatch,
    destination: &RecordBatch,
    key: &str,
    columns: &[String],
) -> Result<(Vec<u32>, Updates, Vec<u32>), String> {
    let source_keys = source.column_by_name(key).ok_or("no key column in source")?.as_string::<i32>();
    let destination_keys = destination.column_by_name(key).ok_or("no key column in destination")?.as_string::<i32>();
    let mut index: HashMap<&str, u32> = HashMap::with_capacity(destination_keys.len());
    for row in 0..destination_keys.len() {
        index.insert(destination_keys.value(row), row as u32);
    }
    let mut pairs: Vec<(Rows, Rows)> = Vec::with_capacity(columns.len());
    for name in columns {
        let data_type = source.column_by_name(name).ok_or_else(|| format!("no column {name}"))?.data_type().clone();
        let converter = RowConverter::new(vec![SortField::new(data_type)]).map_err(|e| e.to_string())?;
        pairs.push((column_rows(source, name, &converter)?, column_rows(destination, name, &converter)?));
    }
    let mut matched = vec![false; destination_keys.len()];
    let mut creates = Vec::new();
    let mut updates = Vec::new();
    for row in 0..source_keys.len() {
        match index.get(source_keys.value(row)) {
            None => creates.push(row as u32),
            Some(&other) => {
                matched[other as usize] = true;
                let mut changed: u64 = 0;
                for (position, (left, right)) in pairs.iter().enumerate() {
                    if left.row(row) != right.row(other as usize) {
                        changed |= 1 << position;
                    }
                }
                if changed != 0 {
                    updates.push((row as u32, other, changed));
                }
            }
        }
    }
    let destination_only = matched.iter().enumerate().filter(|(_, m)| !**m).map(|(row, _)| row as u32).collect();
    Ok((creates, updates, destination_only))
}

/// Returns (source rows to create, (source row, destination row, changed column bits), destination-only rows).
#[pyfunction]
fn compare(
    py: Python<'_>,
    source: PyTable,
    destination: PyTable,
    key: &str,
    columns: Vec<String>,
) -> PyResult<(Vec<u32>, Updates, Vec<u32>)> {
    let source = one_batch(source)?;
    let destination = one_batch(destination)?;
    py.detach(|| compare_batches(&source, &destination, key, &columns)).map_err(PyValueError::new_err)
}

#[pymodule]
fn table_compare_proto(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(compare, module)?)
}
