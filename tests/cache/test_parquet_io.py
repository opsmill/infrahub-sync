"""parquet_io tests — atomic writes, schema enforcement, plan roundtrip."""

from __future__ import annotations

import os
from datetime import UTC
from pathlib import Path
from unittest.mock import Mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyarrow.fs import LocalFileSystem

from infrahub_sync.cache.parquet_io import (
    PLAN_SCHEMA,
    read_table,
    write_plan,
    write_table,
)


def test_write_table_atomically_no_tmp_left(tmp_path: Path) -> None:
    table = pa.table({"x": [1, 2, 3]})
    target = tmp_path / "out.parquet"
    write_table(str(target), table)
    assert target.exists()
    assert not list(tmp_path.glob("*.tmp"))
    read = read_table(str(target))
    assert read.column("x").to_pylist() == [1, 2, 3]


def test_write_table_overwrites_existing(tmp_path: Path) -> None:
    target = tmp_path / "out.parquet"
    write_table(str(target), pa.table({"x": [1]}))
    write_table(str(target), pa.table({"x": [42]}))
    assert read_table(str(target)).column("x").to_pylist() == [42]


def test_read_table_lets_pyarrow_open_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """pyarrow must receive a path, never a Python file object.

    A pyarrow thread can still hold a Python file object after the read returns, and
    the process then sometimes does not exit. That depends on timing, so this test
    checks what pyarrow receives instead of checking that a process exits.
    """
    target = tmp_path / "out.parquet"
    write_table(str(target), pa.table({"x": [1, 2, 3]}))
    recorder = Mock(wraps=pq.read_table)
    monkeypatch.setattr("infrahub_sync.cache.parquet_io.pq.read_table", recorder)

    table = read_table(str(target))

    assert table.column("x").to_pylist() == [1, 2, 3]
    recorder.assert_called_once()
    (source,), kwargs = recorder.call_args
    assert isinstance(source, (str, os.PathLike)), f"pyarrow received a Python object: {source!r}"
    assert Path(source) == target
    assert isinstance(kwargs.get("filesystem"), LocalFileSystem)
    # `None` turns partition inference off. A missing argument leaves it on.
    assert "partitioning" in kwargs
    assert kwargs["partitioning"] is None


@pytest.mark.parametrize(
    "directory",
    [
        pytest.param("env=prod", id="looks-like-a-partition"),
        pytest.param("name=prod", id="looks-like-a-partition-named-as-a-column"),
        pytest.param("s3:/bucket/cache", id="looks-like-a-url"),
        pytest.param("file:cache", id="file-url"),
    ],
)
def test_read_table_returns_what_write_table_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: str
) -> None:
    """The name of the cache directory changes neither the columns nor which file is read."""
    monkeypatch.chdir(tmp_path)
    uri = f"{directory}/out.parquet"
    table = pa.table({"name": ["tag-1", "tag-2"]})
    write_table(uri, table)
    assert read_table(uri).equals(table)


def test_plan_roundtrip(tmp_path: Path) -> None:
    rows = [
        {
            "action": "create",
            "resource": "BuiltinTag",
            "source_id": "tag-1",
            "dest_id": "",
            "attribute": "",
            "old_value": "",
            "new_value": '{"name":"prod"}',
            "owner": "",
            "skip_reason": "",
            "conflict_class": "",
        }
    ]
    write_plan(run_dir=tmp_path, rows=rows)
    table = read_table(str(tmp_path / "plan.parquet"))
    assert table.schema == PLAN_SCHEMA
    assert table.column("action").to_pylist() == ["create"]


def test_write_resource_side_injects_metadata_columns(tmp_path: Path) -> None:
    from datetime import datetime

    from infrahub_sync.cache.parquet_io import (
        read_table,
        write_resource_side,
    )

    rows = [
        {"name": "prod", "description": None},
        {"name": "dev", "description": "dev tag"},
    ]
    extract_ts = datetime(2026, 5, 12, 15, 30, tzinfo=UTC)
    write_resource_side(
        run_dir=tmp_path,
        side="A",
        resource="BuiltinTag",
        rows=rows,  # ty: ignore[invalid-argument-type]
        source_ids=["tag-1", "tag-2"],
        extract_ts=extract_ts,
    )
    table = read_table(str(tmp_path / "A" / "BuiltinTag.parquet"))
    assert table.column("_source_id").to_pylist() == ["tag-1", "tag-2"]
    assert table.column("_tombstone").to_pylist() == [False, False]
    # _extract_ts uses ns-precision UTC.
    ts_col = table.column("_extract_ts").to_pylist()
    assert all(ts == extract_ts for ts in ts_col)
    # Caller-supplied columns preserved.
    assert table.column("name").to_pylist() == ["prod", "dev"]
