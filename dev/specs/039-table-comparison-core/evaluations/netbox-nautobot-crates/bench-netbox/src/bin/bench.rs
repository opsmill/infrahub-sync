//! Reads every record of `dcim/devices/` from the mock server with the `netbox` crate.
//! Usage: bench <base-url> <mode> [page-size] [concurrency]

use futures::stream::{self, StreamExt, TryStreamExt};
use netbox::{Client, ClientConfig, QueryBuilder};
use serde_json::Value;
use std::time::{Duration, Instant};

type AnyError = Box<dyn std::error::Error + Send + Sync>;

/// Use the records, so the optimizer cannot drop the decode: sums the ids and the name lengths.
fn touch_typed(devices: &[netbox::models::Device], acc: &mut (u64, u64)) {
    for d in devices {
        acc.0 += d.id.unwrap_or(0) as u64;
        acc.1 += d.name.as_ref().and_then(|n| n.as_ref()).map_or(0, String::len) as u64;
    }
}

fn touch_value(devices: &[Value], acc: &mut (u64, u64)) {
    for d in devices {
        acc.0 += d.get("id").and_then(Value::as_u64).unwrap_or(0);
        acc.1 += d.get("name").and_then(Value::as_str).map_or(0, str::len) as u64;
    }
}

#[tokio::main]
async fn main() -> Result<(), AnyError> {
    let args: Vec<String> = std::env::args().collect();
    let base = args.get(1).map(String::as_str).unwrap_or("http://127.0.0.1:18080");
    let mode = args.get(2).map(String::as_str).unwrap_or("typed-pages");
    let page_size: usize = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(1000);
    let concurrency: usize = args.get(4).and_then(|v| v.parse().ok()).unwrap_or(4);

    let client = Client::new(
        ClientConfig::new(base, "0123456789abcdef0123456789abcdef01234567")
            .with_timeout(Duration::from_secs(120))
            .with_max_retries(0),
    )?;
    let query = || QueryBuilder::new().limit(page_size).offset(0);
    let started = Instant::now();
    let mut acc = (0u64, 0u64);
    let mut records = 0usize;
    let mut pages = 0usize;

    match mode {
        // typed models, one page in memory at a time
        "typed-pages" => {
            let mut paginator = client.dcim().devices().paginate(Some(query()))?;
            while let Some(page) = paginator.next_page().await? {
                pages += 1;
                records += page.results.len();
                touch_typed(&page.results, &mut acc);
            }
        }
        // typed models, all records held in one Vec
        "typed-collect" => {
            let all = client.dcim().devices().paginate(Some(query()))?.collect_all().await?;
            records = all.len();
            touch_typed(&all, &mut acc);
        }
        // typed models, then each record converted back to a generic JSON value
        "typed-to-value-pages" => {
            let mut paginator = client.dcim().devices().paginate(Some(query()))?;
            while let Some(page) = paginator.next_page().await? {
                pages += 1;
                let generic: Vec<Value> = page
                    .results
                    .iter()
                    .map(serde_json::to_value)
                    .collect::<Result<_, _>>()?;
                records += generic.len();
                touch_value(&generic, &mut acc);
            }
        }
        // run-time path, generic JSON records, one page in memory at a time
        "dynamic-pages" => {
            let mut paginator = client.resource("dcim/devices/").paginate(Some(query()))?;
            while let Some(page) = paginator.next_page().await? {
                pages += 1;
                records += page.results.len();
                touch_value(&page.results, &mut acc);
            }
        }
        // run-time path, generic JSON records, all held in one Vec
        "dynamic-collect" => {
            let all = client.resource("dcim/devices/").paginate(Some(query()))?.collect_all().await?;
            records = all.len();
            touch_value(&all, &mut acc);
        }
        // run-time path, pages requested concurrently by offset through `Resource::list`
        "dynamic-concurrent" => {
            let resource = client.resource("dcim/devices/");
            let first = resource.list(Some(QueryBuilder::new().limit(1).offset(0))).await?;
            let offsets: Vec<usize> = (0..first.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let resource = resource.clone();
                    async move { resource.list(Some(QueryBuilder::new().limit(page_size).offset(offset))).await }
                })
                .buffer_unordered(concurrency);
            while let Some(page) = pages_stream.try_next().await? {
                pages += 1;
                records += page.results.len();
                touch_value(&page.results, &mut acc);
            }
        }
        // run-time path, one spawned task per page, so pages decode on several threads
        "dynamic-spawn" => {
            let resource = client.resource("dcim/devices/");
            let first = resource.list(Some(QueryBuilder::new().limit(1).offset(0))).await?;
            let offsets: Vec<usize> = (0..first.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let resource = resource.clone();
                    tokio::spawn(async move { resource.list(Some(QueryBuilder::new().limit(page_size).offset(offset))).await })
                })
                .buffer_unordered(concurrency);
            while let Some(joined) = pages_stream.next().await {
                let page = joined??;
                pages += 1;
                records += page.results.len();
                touch_value(&page.results, &mut acc);
            }
        }
        // typed models, pages requested concurrently by offset
        "typed-concurrent" => {
            let resource = client.dcim().devices();
            let first = resource.list(Some(QueryBuilder::new().limit(1).offset(0))).await?;
            let offsets: Vec<usize> = (0..first.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let resource = resource.clone();
                    async move { resource.list(Some(QueryBuilder::new().limit(page_size).offset(offset))).await }
                })
                .buffer_unordered(concurrency);
            while let Some(page) = pages_stream.try_next().await? {
                pages += 1;
                records += page.results.len();
                touch_typed(&page.results, &mut acc);
            }
        }
        // the generated `netbox-openapi` function, typed, offsets advanced by hand
        "openapi-pages" => {
            use netbox::openapi::apis::dcim_api::{DcimDevicesListParams, dcim_devices_list};
            let configuration = client.openapi_config()?;
            let mut offset = 0usize;
            loop {
                let params = DcimDevicesListParams {
                    limit: Some(page_size as i32),
                    offset: Some(offset as i32),
                    ..Default::default()
                };
                let page = dcim_devices_list(&configuration, params)
                    .await
                    .map_err(|e| format!("{e}"))?;
                pages += 1;
                records += page.results.len();
                touch_typed(&page.results, &mut acc);
                offset += page.results.len();
                if page.next.flatten().is_none() || page.results.is_empty() {
                    break;
                }
            }
        }
        other => return Err(format!("unknown mode {other}").into()),
    }

    println!(
        "mode={mode} records={records} pages={pages} id_sum={} name_bytes={} elapsed_ms={}",
        acc.0,
        acc.1,
        started.elapsed().as_millis()
    );
    Ok(())
}
