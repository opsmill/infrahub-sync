"""Adapter sources in the product store (spec 031, T161, T193).

The store holds each token as the key identifier, the nonce and the ciphertext that
the service gives it, never as text (FR-072a). Each case runs on the profiles of
``test_adapter_versions.py``: SQLite, the PostgreSQL dialect on SQLite, and a real PostgreSQL server
(``integration``).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.product_store import (
    AdapterSource,
    AdapterSourceExistsError,
    AdapterSourceInUseError,
    AdapterSourceNotFoundError,
    EncryptedValue,
    NewBuildJob,
)
from infrahub_sync.product_store.store import SQLiteRunStore
from tests.product_store.sample_adapters import ADMIN, T0
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.product_store import ProductProjection

_REPOSITORY = "https://git.example.com/network/adapters.git"
_WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
_TOKEN = EncryptedValue(key_id="0123456789abcdef", nonce=b"\x00" * 12, ciphertext=b"\x01\x02\xff" * 7)


def test_a_new_store_has_no_package_index_tables(tmp_path: Path) -> None:
    database = tmp_path / "adapter-sources.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        names = {name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "adapter_sources" in names
    assert "adapter_package_index" not in names
    assert "adapter_package_index_extras" not in names


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter access store's PostgreSQL parameter")


def test_an_adapter_source_keeps_its_address_and_the_three_parts_of_its_token(projection: ProductProjection) -> None:
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=_TOKEN, actor=ADMIN, now=T0)
    projection.create_adapter_source(
        name="opsmill", address="https://github.com/opsmill/infrahub-sync", token=None, actor=ADMIN, now=T0
    )

    sources = projection.list_adapter_sources()

    assert [(source.name, source.token) for source in sources] == [("opsmill", None), ("private", _TOKEN)]
    private = projection.read_adapter_source("private")
    assert private is not None
    assert (private.address, private.created_by, private.created_at, private.updated_by) == (
        _REPOSITORY,
        ADMIN,
        T0,
        None,
    )
    assert projection.read_adapter_source("missing") is None


def test_a_second_adapter_source_with_a_known_name_is_refused(projection: ProductProjection) -> None:
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=None, actor=ADMIN, now=T0)

    with pytest.raises(AdapterSourceExistsError):
        projection.create_adapter_source(name="private", address=_REPOSITORY, token=None, actor=ADMIN, now=T0)


def test_a_token_changes_only_for_the_address_it_was_encrypted_for(projection: ProductProjection) -> None:
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=None, actor=ADMIN, now=T0)

    changed = projection.set_adapter_source_token(
        name="private", address=_REPOSITORY, token=_TOKEN, actor=ADMIN, now=T0
    )

    assert (changed.token, changed.updated_by, changed.updated_at) == (_TOKEN, ADMIN, T0)
    with pytest.raises(AdapterSourceNotFoundError):
        projection.set_adapter_source_token(
            name="private", address="https://other.example.com/a.git", token=None, actor=ADMIN, now=T0
        )
    with pytest.raises(AdapterSourceNotFoundError):
        projection.set_adapter_source_token(name="missing", address=_REPOSITORY, token=None, actor=ADMIN, now=T0)


@pytest.mark.parametrize("state", ["waiting", "building"])
def test_a_deletion_is_refused_while_a_build_job_of_the_adapter_source_is_in_progress(
    projection: ProductProjection, state: str
) -> None:
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=_TOKEN, actor=ADMIN, now=T0)
    projection.create_build_job(
        NewBuildJob(
            build_job_id="build-1",
            source_kind="adapter-source",
            reason="build",
            requested_by=ADMIN,
            adapter_source_name="private",
            adapter_source_address=_REPOSITORY,
            git_reference="v1.0.0",
        ),
        now=T0,
    )
    if state == "building":
        projection.take_build_job("build-1", worker_identity=_WORKER, time_limit_seconds=600, now=T0)

    with pytest.raises(AdapterSourceInUseError) as refused:
        projection.delete_adapter_source(name="private")

    assert refused.value.build_job_ids == ("build-1",)
    assert projection.read_adapter_source("private") is not None
    if state == "waiting":
        projection.end_waiting_build_job("build-1", now=T0)
    else:
        projection.end_build_job(
            "build-1", worker_identity=_WORKER, state="failed", cause="adapter-build-failed", now=T0
        )
    deleted = projection.delete_adapter_source(name="private")
    assert deleted.name == "private"
    assert projection.read_adapter_source("private") is None
    with pytest.raises(AdapterSourceNotFoundError):
        projection.delete_adapter_source(name="private")


def _job_of(source: AdapterSource) -> NewBuildJob:
    return NewBuildJob(
        build_job_id="build-1",
        source_kind="adapter-source",
        reason="build",
        requested_by=ADMIN,
        adapter_source_name=source.name,
        adapter_source_address=source.address,
        git_reference="adapter-acme/1.0.0",
        directory="adapters/acme",
        check=True,
    )


def test_a_build_job_of_an_adapter_source_copies_its_address_under_its_lock(projection: ProductProjection) -> None:
    """T163: the job is built from the locked row, so it holds the address stored with the adapter source."""
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=_TOKEN, actor=ADMIN, now=T0)
    seen: list[str] = []

    def job_for(source: AdapterSource) -> NewBuildJob:
        seen.append(source.address)
        return _job_of(source)

    job = projection.create_adapter_source_build_job("private", job_for, now=T0)

    assert seen == [_REPOSITORY]
    assert (job.state, job.adapter_source_name, job.adapter_source_address) == ("waiting", "private", _REPOSITORY)
    assert (job.git_reference, job.directory, job.check) == ("adapter-acme/1.0.0", "adapters/acme", True)
    # The deletion takes the same lock and sees the job.
    with pytest.raises(AdapterSourceInUseError):
        projection.delete_adapter_source(name="private")


def test_a_build_job_of_an_unknown_adapter_source_is_not_recorded(projection: ProductProjection) -> None:
    with pytest.raises(AdapterSourceNotFoundError):
        projection.create_adapter_source_build_job("missing", _job_of, now=T0)

    assert projection.read_build_job("build-1") is None
