"""The adapter settings have the defaults of the contract and refuse a value they do not accept.

The package index settings of the sync workers and of the Sync API (T238) are here too.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files.loading import ADAPTER_UNPACK_DIR_SETTING
from infrahub_sync.service import settings as settings_module
from infrahub_sync.service.settings import (
    ADAPTER_LIMIT_MAXIMUM,
    ADAPTER_MAX_MEMBERS_ENV,
    ADAPTER_SOURCE_MAX_BYTES_ENV,
    ADAPTER_UNPACK_DIR_ENV,
    ADAPTER_UNPACKED_MAX_BYTES_ENV,
    RUNTIME_EXTRA_INDEX_URLS_ENV,
    RUNTIME_INDEX_URL_ENV,
    RUNTIME_NETRC_FILE_ENV,
    AdapterSettingsError,
    adapter_max_members,
    adapter_unpack_dir,
    adapter_unpacked_max_bytes,
    runtime_network,
    runtime_package_indexes,
    validate_settings,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    LimitReader = Callable[[Mapping[str, str] | None], int]

MEBIBYTE = 1024 * 1024

LIMITS = [
    pytest.param(adapter_unpacked_max_bytes, ADAPTER_UNPACKED_MAX_BYTES_ENV, 256 * MEBIBYTE, id="unpacked-max-bytes"),
    pytest.param(adapter_max_members, ADAPTER_MAX_MEMBERS_ENV, 40_000, id="max-members"),
]
LIMIT_READERS = [
    pytest.param(adapter_unpacked_max_bytes, ADAPTER_UNPACKED_MAX_BYTES_ENV, id="unpacked-max-bytes"),
    pytest.param(adapter_max_members, ADAPTER_MAX_MEMBERS_ENV, id="max-members"),
]


@pytest.mark.parametrize(
    ("variable", "name"),
    [
        (ADAPTER_UNPACKED_MAX_BYTES_ENV, "INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES"),
        (ADAPTER_MAX_MEMBERS_ENV, "INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS"),
        (ADAPTER_UNPACK_DIR_ENV, "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"),
    ],
)
def test_each_setting_has_the_variable_name_of_the_contract(variable: str, name: str) -> None:
    assert variable == name


def test_the_loading_step_names_the_unpack_setting_that_the_worker_reads() -> None:
    """The message of `adapter-unpack-dir-noexec` names the setting; the loading step imports no service module."""
    assert ADAPTER_UNPACK_DIR_SETTING == ADAPTER_UNPACK_DIR_ENV


def test_the_limit_on_the_cache_of_adapter_files_is_removed() -> None:
    """T222: the cache of adapter files on a worker is removed with the adapter file, and so is its limit."""
    assert not hasattr(settings_module, "adapter_cache_max_bytes")
    assert "INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES" not in Path(settings_module.__file__).read_text(encoding="utf-8")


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


def test_the_sync_api_refuses_to_start_with_a_source_setting_it_does_not_accept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Sync API reads the limit of a source archive for an install (T156)."""
    monkeypatch.setenv(ADAPTER_SOURCE_MAX_BYTES_ENV, "16MiB")

    with pytest.raises(ValueError, match=ADAPTER_SOURCE_MAX_BYTES_ENV):
        validate_settings()


def test_the_limit_on_the_size_of_one_adapter_file_is_removed() -> None:
    """T247: the build of adapter files on a worker was the last reader of the limit, so it goes with the build."""
    assert not hasattr(settings_module, "adapter_file_max_bytes")
    assert "INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES" not in Path(settings_module.__file__).read_text(encoding="utf-8")


# --- The package index settings of the sync workers and of the Sync API (T238, FR-066, FR-068, FR-073a) -----


_RUNTIME_MIRROR = "https://Mirror.Example/simple/"
_RUNTIME_SECRET = "runtime-netrc-password-5e2a"  # noqa: S105 - a value of the test


def _runtime_netrc(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "runtime-netrc"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("variable", "name"),
    [
        (RUNTIME_INDEX_URL_ENV, "INFRAHUB_SYNC_RUNTIME_INDEX_URL"),
        (RUNTIME_EXTRA_INDEX_URLS_ENV, "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS"),
        (RUNTIME_NETRC_FILE_ENV, "INFRAHUB_SYNC_RUNTIME_NETRC_FILE"),
    ],
)
def test_each_package_index_setting_has_the_name_that_t228_decided(variable: str, name: str) -> None:
    assert variable == name


def test_the_runtime_defaults_are_the_public_index_with_no_additional_index_and_no_netrc_file() -> None:
    setting = runtime_package_indexes({})

    assert setting.main.address == "https://pypi.org/simple/"
    assert (setting.main.username, setting.main.password) == (None, None)
    assert setting.additional == ()


def test_an_empty_runtime_value_is_read_as_unset() -> None:
    setting = runtime_package_indexes(
        {RUNTIME_INDEX_URL_ENV: "", RUNTIME_EXTRA_INDEX_URLS_ENV: "  ", RUNTIME_NETRC_FILE_ENV: ""}
    )

    assert setting.main.address == "https://pypi.org/simple/"
    assert setting.additional == ()


def test_the_runtime_additional_indexes_are_separated_by_spaces_and_kept_in_order() -> None:
    setting = runtime_package_indexes(
        {
            RUNTIME_INDEX_URL_ENV: _RUNTIME_MIRROR,
            RUNTIME_EXTRA_INDEX_URLS_ENV: " https://b.example/simple/   https://a.example/simple/\thttps://c.example/x/ ",
        }
    )

    assert setting.main.address == _RUNTIME_MIRROR
    assert [index.address for index in setting.additional] == [
        "https://b.example/simple/",
        "https://a.example/simple/",
        "https://c.example/x/",
    ]


def test_the_runtime_netrc_entry_of_the_host_of_each_index_is_taken_without_regard_to_letter_case(
    tmp_path: Path,
) -> None:
    netrc_file = _runtime_netrc(
        tmp_path,
        f"machine mirror.EXAMPLE login sync password {_RUNTIME_SECRET}\n"
        "machine other.example login other password other-password\n",
    )

    setting = runtime_package_indexes(
        {
            RUNTIME_INDEX_URL_ENV: _RUNTIME_MIRROR,
            RUNTIME_EXTRA_INDEX_URLS_ENV: "https://public.example/simple/",
            RUNTIME_NETRC_FILE_ENV: str(netrc_file),
        }
    )

    assert (setting.main.username, setting.main.password) == ("sync", _RUNTIME_SECRET)
    (public,) = setting.additional
    assert (public.username, public.password) == (None, None)
    assert _RUNTIME_SECRET not in repr(setting)


def test_a_runtime_netrc_default_entry_is_not_used(tmp_path: Path) -> None:
    netrc_file = _runtime_netrc(tmp_path, f"default login anyone password {_RUNTIME_SECRET}\n")

    setting = runtime_package_indexes({RUNTIME_INDEX_URL_ENV: _RUNTIME_MIRROR, RUNTIME_NETRC_FILE_ENV: str(netrc_file)})

    assert (setting.main.username, setting.main.password) == (None, None)


def test_two_runtime_indexes_on_one_host_share_one_entry(tmp_path: Path) -> None:
    netrc_file = _runtime_netrc(tmp_path, f"machine mirror.example login sync password {_RUNTIME_SECRET}\n")

    setting = runtime_package_indexes(
        {
            RUNTIME_INDEX_URL_ENV: "https://mirror.example/pypi/simple/",
            RUNTIME_EXTRA_INDEX_URLS_ENV: "https://mirror.example:8443/isolation/simple/",
            RUNTIME_NETRC_FILE_ENV: str(netrc_file),
        }
    )

    assert [(index.username, index.password) for index in setting.indexes] == [
        ("sync", _RUNTIME_SECRET),
        ("sync", _RUNTIME_SECRET),
    ]


def _runtime_refused_cases(tmp_path: Path) -> dict[str, tuple[str, dict[str, str]]]:
    missing = tmp_path / "no-such-netrc"
    broken = _runtime_netrc(tmp_path, "a-token-that-starts-no-entry mirror.example\n")
    directory = tmp_path / "a-directory"
    directory.mkdir()
    return {
        "not-https": (RUNTIME_INDEX_URL_ENV, {RUNTIME_INDEX_URL_ENV: "http://value-2a.example/simple/"}),
        "user": (RUNTIME_INDEX_URL_ENV, {RUNTIME_INDEX_URL_ENV: "https://value-2b@mirror.example/simple/"}),
        "password": (
            RUNTIME_EXTRA_INDEX_URLS_ENV,
            {RUNTIME_EXTRA_INDEX_URLS_ENV: "https://user:value-2c@mirror.example/simple/"},
        ),
        "query": (
            RUNTIME_EXTRA_INDEX_URLS_ENV,
            {RUNTIME_EXTRA_INDEX_URLS_ENV: "https://mirror.example/simple/?value-2d"},
        ),
        "fragment": (RUNTIME_INDEX_URL_ENV, {RUNTIME_INDEX_URL_ENV: "https://mirror.example/simple/#value-2e"}),
        "named-twice": (
            RUNTIME_EXTRA_INDEX_URLS_ENV,
            {
                RUNTIME_INDEX_URL_ENV: "https://value-2f.example/simple/",
                RUNTIME_EXTRA_INDEX_URLS_ENV: "https://VALUE-2F.example/simple",
            },
        ),
        "netrc-missing": (RUNTIME_NETRC_FILE_ENV, {RUNTIME_NETRC_FILE_ENV: str(missing)}),
        "netrc-directory": (RUNTIME_NETRC_FILE_ENV, {RUNTIME_NETRC_FILE_ENV: str(directory)}),
        "netrc-unparsable": (RUNTIME_NETRC_FILE_ENV, {RUNTIME_NETRC_FILE_ENV: str(broken)}),
    }


@pytest.mark.parametrize(
    "case",
    [
        "not-https",
        "user",
        "password",
        "query",
        "fragment",
        "named-twice",
        "netrc-missing",
        "netrc-directory",
        "netrc-unparsable",
    ],
)
def test_a_refused_runtime_value_names_the_variable_and_not_the_value(tmp_path: Path, case: str) -> None:
    variable, environ = _runtime_refused_cases(tmp_path)[case]

    with pytest.raises(AdapterSettingsError) as raised:
        runtime_package_indexes(environ)

    assert variable in str(raised.value)
    for value in environ.values():
        assert value not in str(raised.value)


def test_the_network_of_a_worker_and_of_the_sync_api_takes_the_proxy_and_the_certificates_and_nothing_else(
    tmp_path: Path,
) -> None:
    """The proxy variables, the certificate bundle and the indexes; no other variable of the environment (FR-073a)."""
    netrc_file = _runtime_netrc(tmp_path, f"machine mirror.example login sync password {_RUNTIME_SECRET}\n")
    environ = {
        RUNTIME_INDEX_URL_ENV: _RUNTIME_MIRROR,
        RUNTIME_NETRC_FILE_ENV: str(netrc_file),
        "HTTPS_PROXY": "http://proxy.example:3128",
        "no_proxy": "internal.example",
        "ALL_PROXY": "socks5://not-passed.example",
        "SSL_CERT_FILE": "/etc/infrahub-sync/ca-bundle.pem",
        "INFRAHUB_SYNC_DATABASE_URL": "postgresql://not-passed",
        "INFRAHUB_SYNC_BUILD_INDEX_URL": "https://build-index.example/simple/",
    }

    network = runtime_network(environ)

    assert network.setting.main.address == _RUNTIME_MIRROR
    assert network.setting.main.password == _RUNTIME_SECRET
    assert network.proxy == {"HTTPS_PROXY": "http://proxy.example:3128", "no_proxy": "internal.example"}
    assert network.ca_bundle == Path("/etc/infrahub-sync/ca-bundle.pem")
    assert runtime_network({}).ca_bundle is None
    assert _RUNTIME_SECRET in network.secret_values
    assert _RUNTIME_SECRET not in repr(network)


@pytest.mark.parametrize(
    "variable",
    [RUNTIME_INDEX_URL_ENV, RUNTIME_EXTRA_INDEX_URLS_ENV, RUNTIME_NETRC_FILE_ENV],
)
def test_the_sync_api_refuses_to_start_with_a_package_index_setting_it_does_not_accept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, variable: str
) -> None:
    """The Sync API reads the package indexes for the metadata of each locked wheel of an install (T235)."""
    value = str(tmp_path / "no-such-netrc") if variable == RUNTIME_NETRC_FILE_ENV else "http://plain.example/simple/"
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValueError, match=variable):
        validate_settings()


def test_the_runtime_index_is_not_mapped_onto_the_build_settings_any_more() -> None:
    """T239: the worker reads `INFRAHUB_SYNC_RUNTIME_INDEX_URL` as a setting of its own."""
    service = Path(settings_module.__file__).parent
    source = (service / "flow.py").read_text(encoding="utf-8")
    assert "INFRAHUB_SYNC_BUILD_INDEX_URL" not in source
    assert not (service / "git_adapter_runtime.py").exists()
