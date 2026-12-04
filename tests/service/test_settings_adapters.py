"""The adapter file settings have the defaults of the contract and refuse a value they do not accept."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files.loading import ADAPTER_UNPACK_DIR_SETTING
from infrahub_sync.service import settings as settings_module
from infrahub_sync.service.settings import (
    ADAPTER_CACHE_MAX_BYTES_ENV,
    ADAPTER_FILE_MAX_BYTES_ENV,
    ADAPTER_LIMIT_MAXIMUM,
    ADAPTER_MAX_MEMBERS_ENV,
    ADAPTER_SOURCE_MAX_BYTES_ENV,
    ADAPTER_UNPACK_DIR_ENV,
    ADAPTER_UNPACKED_MAX_BYTES_ENV,
    BUILD_TIMEOUT_ENV,
    AdapterSettingsError,
    adapter_cache_max_bytes,
    adapter_file_max_bytes,
    adapter_max_members,
    adapter_unpack_dir,
    adapter_unpacked_max_bytes,
    validate_settings,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    LimitReader = Callable[[Mapping[str, str] | None], int]

MEBIBYTE = 1024 * 1024

LIMITS = [
    pytest.param(adapter_file_max_bytes, ADAPTER_FILE_MAX_BYTES_ENV, 64 * MEBIBYTE, id="file-max-bytes"),
    pytest.param(adapter_unpacked_max_bytes, ADAPTER_UNPACKED_MAX_BYTES_ENV, 256 * MEBIBYTE, id="unpacked-max-bytes"),
    pytest.param(adapter_max_members, ADAPTER_MAX_MEMBERS_ENV, 40_000, id="max-members"),
    pytest.param(adapter_cache_max_bytes, ADAPTER_CACHE_MAX_BYTES_ENV, 256 * MEBIBYTE, id="cache-max-bytes"),
]
LIMIT_READERS = [
    pytest.param(adapter_file_max_bytes, ADAPTER_FILE_MAX_BYTES_ENV, id="file-max-bytes"),
    pytest.param(adapter_unpacked_max_bytes, ADAPTER_UNPACKED_MAX_BYTES_ENV, id="unpacked-max-bytes"),
    pytest.param(adapter_max_members, ADAPTER_MAX_MEMBERS_ENV, id="max-members"),
    pytest.param(adapter_cache_max_bytes, ADAPTER_CACHE_MAX_BYTES_ENV, id="cache-max-bytes"),
]


@pytest.mark.parametrize(
    ("variable", "name"),
    [
        (ADAPTER_FILE_MAX_BYTES_ENV, "INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES"),
        (ADAPTER_UNPACKED_MAX_BYTES_ENV, "INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES"),
        (ADAPTER_MAX_MEMBERS_ENV, "INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS"),
        (ADAPTER_CACHE_MAX_BYTES_ENV, "INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES"),
        (ADAPTER_UNPACK_DIR_ENV, "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"),
    ],
)
def test_each_setting_has_the_variable_name_of_the_contract(variable: str, name: str) -> None:
    assert variable == name


def test_the_loading_step_names_the_unpack_setting_that_the_worker_reads() -> None:
    """The message of `adapter-unpack-dir-noexec` names the setting; the loading step imports no service module."""
    assert ADAPTER_UNPACK_DIR_SETTING == ADAPTER_UNPACK_DIR_ENV


def test_the_setting_that_allowed_files_without_a_signature_is_removed() -> None:
    """FR-019 is removed (decision F of 2026-11-30): no setting reads INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS."""
    assert not [name for name in vars(settings_module) if "UNSIGNED" in name.upper()]
    assert "INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS" not in Path(settings_module.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize(("read", "variable", "default"), LIMITS)
def test_an_unset_limit_has_the_default_of_the_contract(read: LimitReader, variable: str, default: int) -> None:
    assert read({}) == default, variable


@pytest.mark.parametrize(("read", "variable", "default"), LIMITS)
@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", 1), (" 4096 ", 4096), ("0005", 5), (str(ADAPTER_LIMIT_MAXIMUM), ADAPTER_LIMIT_MAXIMUM)],
)
def test_a_positive_whole_number_sets_the_limit(
    read: LimitReader, variable: str, default: int, value: str, expected: int
) -> None:
    assert expected != default
    assert read({variable: value}) == expected


@pytest.mark.parametrize(("read", "variable"), LIMIT_READERS)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="spaces"),
        "0",
        "-1",
        "+5",
        "1.5",
        "64MiB",
        "1e6",
        pytest.param("\u0665", id="digit-that-is-not-ascii"),
        pytest.param(str(ADAPTER_LIMIT_MAXIMUM + 1), id="above-the-maximum"),
        pytest.param("7" * 5000, id="5000-digits"),
    ],
)
def test_a_limit_that_is_not_a_positive_whole_number_is_refused_and_names_the_variable(
    read: LimitReader, variable: str, value: str
) -> None:
    with pytest.raises(AdapterSettingsError, match=variable) as error:
        read({variable: value})

    assert isinstance(error.value, ValueError)
    if value.strip() and value.strip() not in {"0", "1"}:
        assert value.strip() not in str(error.value)


@pytest.mark.parametrize(("read", "variable", "default"), LIMITS)
def test_a_limit_is_read_from_the_environment_of_the_process(
    monkeypatch: pytest.MonkeyPatch, read: LimitReader, variable: str, default: int
) -> None:
    monkeypatch.setenv(variable, str(default + 1))

    assert read(None) == default + 1


def test_an_unset_unpack_directory_means_the_scratch_directory_of_the_stage() -> None:
    assert adapter_unpack_dir({}) is None


@pytest.mark.parametrize("value", ["/var/lib/infrahub-sync/adapters", "/", "/tmp/with space/adapters"])  # noqa: S108
def test_an_absolute_unpack_directory_is_returned_as_written(value: str) -> None:
    assert adapter_unpack_dir({ADAPTER_UNPACK_DIR_ENV: value}) == Path(value)


def test_the_unpack_directory_does_not_have_to_exist(tmp_path: Path) -> None:
    missing = tmp_path / "not-created"

    assert adapter_unpack_dir({ADAPTER_UNPACK_DIR_ENV: str(missing)}) == missing
    assert not missing.exists()


@pytest.mark.parametrize(
    "value", ["", " ", "adapters", "./adapters", "../adapters", "~/adapters", " /adapters", "/adapters "]
)
def test_an_unpack_directory_that_is_not_an_absolute_path_is_refused_and_names_the_variable(value: str) -> None:
    with pytest.raises(AdapterSettingsError, match=ADAPTER_UNPACK_DIR_ENV) as error:
        adapter_unpack_dir({ADAPTER_UNPACK_DIR_ENV: value})

    if value.strip():
        assert value.strip() not in str(error.value)


def test_the_unpack_directory_is_read_from_the_environment_of_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ADAPTER_UNPACK_DIR_ENV, "/srv/adapters")

    assert adapter_unpack_dir() == Path("/srv/adapters")


def test_no_setting_changes_where_the_list_of_the_image_is_read() -> None:
    """Decision 4 of 2026-11-30: the development setting of the list is removed."""
    assert not [name for name in vars(settings_module) if "IMAGE_ADAPTER" in name.upper()]
    assert "INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST" not in Path(settings_module.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("variable", [ADAPTER_SOURCE_MAX_BYTES_ENV, BUILD_TIMEOUT_ENV])
def test_the_sync_api_refuses_to_start_with_a_source_or_build_setting_it_does_not_accept(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """The Sync API reads both settings for a source install and the waiting limit of a build job (T156)."""
    monkeypatch.setenv(variable, "16MiB")

    with pytest.raises(ValueError, match=variable):
        validate_settings()
