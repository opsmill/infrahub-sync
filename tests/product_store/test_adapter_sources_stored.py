"""The stored source of an adapter version (spec 031, data-model.md, "The stored source", T232).

During an install, the Sync API stores the source that it fetched from Git: the adapter directory, the root
``pyproject.toml`` and ``uv.lock``, and the workspace members that the adapter uses. The source row, the version
row and the history entry are written in one transaction, or not at all (FR-062, FR-091). The SHA-256 of the
source is ``adapter_versions.sha256`` (FR-013). A source over the size limit is refused before anything is
stored. An install of the same name, version and checksum stores the source again when it was removed (FR-014).
The row holds no token and no wheel.

Each case runs on the profiles of ``test_adapter_installs.py``: SQLite, the PostgreSQL store class over SQLite,
and a real PostgreSQL server (``integration``, with ``PRODUCT_STORE_TEST_POSTGRESQL_DSN``).
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.adapter_files.source_archive import SOURCE_ARCHIVE_MAX_BYTES
from infrahub_sync.product_store import AdapterVersionExistsError
from infrahub_sync.product_store.adapter_sources_stored import (
    StoredSource,
    StoredSourceTooLargeError,
    pack_source,
    unpack_source,
)
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_SOURCE,
    T0,
    install_sample,
    new_sample_version,
    sample_source_files,
    sample_stored_source,
)
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import AdapterAction, ProductProjection

_TOKEN = "ghp_" + "t" * 36


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the stored source's PostgreSQL parameter")


def _rows(projection: ProductProjection, statement: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    records = cast("Any", projection._records)
    with records._reading() as cursor:
        cursor.execute(records._sql(statement), parameters)
        return [tuple(row) for row in cursor.fetchall()]


def _counts(projection: ProductProjection) -> tuple[int, ...]:
    return tuple(
        _rows(projection, f"SELECT count(*) FROM {table}")[0][0]  # noqa: S608 - constant table names.
        for table in ("adapter_version_sources", "adapter_versions", "adapter_history")
    )


# --- The format of a stored source -----------------------------------------------------------------


def test_the_bytes_of_a_source_depend_only_on_its_paths_and_contents() -> None:
    files = {"b/module.py": b"VALUE = 1\n", "a/pyproject.toml": b"[project]\n", "uv.lock": b"version = 1\n"}

    first = pack_source(files)
    second = pack_source(dict(reversed(list(files.items()))))

    assert first == second
    assert first.sha256 == hashlib.sha256(first.content).hexdigest()
    assert unpack_source(first.content) == files


def test_a_source_over_the_size_limit_is_refused_with_the_code_of_the_limit() -> None:
    with pytest.raises(StoredSourceTooLargeError) as raised:
        pack_source({"uv.lock": b"x" * 64}, max_bytes=32)

    assert raised.value.code == "adapter-source-too-large"
    assert raised.value.details == {"limit": "source", "maximum": 32}


def test_the_default_limit_is_the_limit_of_a_source_archive() -> None:
    with pytest.raises(StoredSourceTooLargeError):
        pack_source({"uv.lock": b"x" * SOURCE_ARCHIVE_MAX_BYTES})


def test_a_source_that_holds_a_wheel_is_refused() -> None:
    with pytest.raises(ValueError, match="wheel"):
        pack_source({"dist/sample-1.0.0-py3-none-any.whl": b"PK"})


# --- The install writes the source ------------------------------------------------------------------


def test_an_install_writes_the_source_the_version_and_the_history_entry(projection: ProductProjection) -> None:
    action = install_sample(projection, "1.0.0")

    stored = projection.read_stored_source(SAMPLE, "1.0.0")
    assert stored is not None
    assert stored == sample_stored_source("1.0.0")
    assert unpack_source(stored.content) == sample_source_files("1.0.0")
    version = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert version is not None
    assert version.sha256 == stored.sha256 == action.sha256
    (entry,) = projection.read_adapter_history(SAMPLE).items
    assert entry.sha256 == stored.sha256
    assert _counts(projection) == (1, 1, 1)


def test_the_version_row_records_what_the_install_fetched(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")

    version = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert version is not None
    expected = new_sample_version("1.0.0")
    assert (
        version.adapter_source_name,
        version.adapter_source_address,
        version.git_reference,
        version.directory,
        version.git_commit,
        version.lock_sha256,
    ) == (
        expected.adapter_source_name,
        expected.adapter_source_address,
        expected.git_reference,
        expected.directory,
        expected.git_commit,
        hashlib.sha256(sample_source_files("1.0.0")["uv.lock"]).hexdigest(),
    )


def test_a_failed_install_writes_no_source_no_version_and_no_history_entry(projection: ProductProjection) -> None:
    class _EventFailedError(RuntimeError):
        pass

    def failing_event(_action: AdapterAction) -> Any:  # noqa: ANN401 - never returns.
        raise _EventFailedError

    with pytest.raises(_EventFailedError):
        projection.install_adapter_version(
            new_sample_version("1.0.0"),
            stored_source=sample_stored_source("1.0.0"),
            actor=ADMIN,
            reason="a test install",
            source=SAMPLE_SOURCE,
            now=T0,
            event_for=failing_event,
        )

    assert _counts(projection) == (0, 0, 0)
    assert projection.read_stored_source(SAMPLE, "1.0.0") is None


def test_a_source_whose_checksum_is_not_the_checksum_of_the_version_is_refused(
    projection: ProductProjection,
) -> None:
    other = pack_source({**sample_source_files("1.0.0"), "extra.txt": b"another file\n"})

    with pytest.raises(ValueError, match="checksum"):
        projection.install_adapter_version(
            new_sample_version("1.0.0"),
            stored_source=other,
            actor=ADMIN,
            reason="a test install",
            source=SAMPLE_SOURCE,
            now=T0,
        )

    assert _counts(projection) == (0, 0, 0)


def test_a_source_over_the_size_limit_stores_nothing(projection: ProductProjection) -> None:
    stored = sample_stored_source("1.0.0")

    with pytest.raises(StoredSourceTooLargeError):
        projection.install_adapter_version(
            new_sample_version("1.0.0"),
            stored_source=stored,
            max_source_bytes=stored.size_bytes - 1,
            actor=ADMIN,
            reason="a test install",
            source=SAMPLE_SOURCE,
            now=T0,
        )

    assert _counts(projection) == (0, 0, 0)


def test_an_install_with_check_stores_no_source(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0", check=True)

    assert _counts(projection) == (0, 0, 0)


def test_an_install_of_the_same_version_stores_its_removed_source_again(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")
    # The install of 1.1.0 removes the stored source of 1.0.0, which no run uses (FR-096).
    install_sample(projection, "1.1.0")
    assert projection.read_stored_source(SAMPLE, "1.0.0") is None

    action = install_sample(projection, "1.0.0")

    assert action.outcome == "restored"
    assert projection.read_stored_source(SAMPLE, "1.0.0") == sample_stored_source("1.0.0")
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_another_checksum_for_a_known_version_is_refused_and_stores_no_source(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")
    other = pack_source({**sample_source_files("1.0.0"), "extra.txt": b"another file\n"})
    new = new_sample_version("1.0.0").model_copy(update={"sha256": other.sha256})

    with pytest.raises(AdapterVersionExistsError):
        projection.install_adapter_version(
            new, stored_source=other, actor=ADMIN, reason="a test install", source=SAMPLE_SOURCE, now=T0
        )

    assert projection.read_stored_source(SAMPLE, "1.0.0") == sample_stored_source("1.0.0")
    assert _counts(projection) == (1, 1, 1)


def test_the_row_holds_no_token_and_no_wheel(projection: ProductProjection) -> None:
    projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason="a test install",
        source=SAMPLE_SOURCE,
        secrets=(_TOKEN,),
        now=T0,
    )

    (row,) = _rows(projection, "SELECT * FROM adapter_version_sources")
    assert all(_TOKEN not in str(value) for value in row)
    stored = projection.read_stored_source(SAMPLE, "1.0.0")
    assert isinstance(stored, StoredSource)
    assert not [path for path in unpack_source(stored.content) if path.endswith(".whl")]
