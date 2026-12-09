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
    AdapterSourceExistsError,
    AdapterSourceNotFoundError,
    EncryptedValue,
)
from infrahub_sync.product_store.store import SQLiteRunStore
from tests.product_store.sample_adapters import ADMIN, T0
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.product_store import ProductProjection

_REPOSITORY = "https://git.example.com/network/adapters.git"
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


def test_a_deletion_of_an_adapter_source_that_no_version_uses_removes_it(projection: ProductProjection) -> None:
    """T247: the build jobs that refused a deletion are removed; an adapter source no version uses is deleted."""
    projection.create_adapter_source(name="private", address=_REPOSITORY, token=_TOKEN, actor=ADMIN, now=T0)

    deleted = projection.delete_adapter_source(name="private")

    assert deleted.name == "private"
    assert projection.read_adapter_source("private") is None
    assert not hasattr(projection, "create_adapter_source_build_job")
    with pytest.raises(AdapterSourceNotFoundError):
        projection.delete_adapter_source(name="private")
