"""The build network settings of the build worker (spec 031, T189; FR-068).

The deployment sets the package indexes of a build in the environment of the build worker:
``INFRAHUB_SYNC_BUILD_INDEX_URL``, ``INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`` and
``INFRAHUB_SYNC_BUILD_NETRC_FILE``. A value that breaks a rule ends each build job that the worker
takes with ``adapter-build-worker-settings-invalid``, and the log names the variable, never its value.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("prefect")

from infrahub_sync.product_store import NewBuildJob, local_product_projection
from infrahub_sync.service.adapter_build_flow import run_worker_build_job, worker_build_environment
from infrahub_sync.service.settings import (
    BUILD_EXTRA_INDEX_URLS_ENV,
    BUILD_INDEX_URL_ENV,
    BUILD_NETRC_FILE_ENV,
    AdapterSettingsError,
    build_package_indexes,
)

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

_WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
_T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
_CAUSE = "adapter-build-worker-settings-invalid"
_MIRROR = "https://Mirror.Example/simple/"
_SECRET = "netrc-password-8c1f"  # noqa: S105 - a value of the test


@pytest.fixture(name="projection")
def _projection(tmp_path: Path) -> ProductProjection:
    return local_product_projection(tmp_path.resolve())


def _netrc(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "build-netrc"
    path.write_text(text, encoding="utf-8")
    return path


# --- The values that are accepted -------------------------------------------------------------------


def test_the_defaults_are_the_public_index_with_no_additional_index_and_no_netrc_file() -> None:
    setting = build_package_indexes({})

    assert setting.main.address == "https://pypi.org/simple/"
    assert (setting.main.username, setting.main.password) == (None, None)
    assert setting.additional == ()


def test_an_empty_value_is_read_as_unset() -> None:
    setting = build_package_indexes(
        {BUILD_INDEX_URL_ENV: "", BUILD_EXTRA_INDEX_URLS_ENV: "  ", BUILD_NETRC_FILE_ENV: ""}
    )

    assert setting.main.address == "https://pypi.org/simple/"
    assert setting.additional == ()


def test_the_additional_indexes_are_separated_by_spaces_and_kept_in_order() -> None:
    setting = build_package_indexes(
        {
            BUILD_INDEX_URL_ENV: _MIRROR,
            BUILD_EXTRA_INDEX_URLS_ENV: " https://b.example/simple/   https://a.example/simple/\thttps://c.example/x/ ",
        }
    )

    assert setting.main.address == _MIRROR
    assert [index.address for index in setting.additional] == [
        "https://b.example/simple/",
        "https://a.example/simple/",
        "https://c.example/x/",
    ]


def test_the_netrc_entry_of_the_host_of_each_index_is_taken_without_regard_to_letter_case(tmp_path: Path) -> None:
    netrc_file = _netrc(
        tmp_path,
        f"machine mirror.EXAMPLE login sync password {_SECRET}\n"
        "machine other.example login other password other-password\n",
    )

    setting = build_package_indexes(
        {
            BUILD_INDEX_URL_ENV: _MIRROR,
            BUILD_EXTRA_INDEX_URLS_ENV: "https://public.example/simple/",
            BUILD_NETRC_FILE_ENV: str(netrc_file),
        }
    )

    assert (setting.main.username, setting.main.password) == ("sync", _SECRET)
    (public,) = setting.additional
    assert (public.username, public.password) == (None, None)
    assert _SECRET not in repr(setting)


def test_a_default_entry_is_not_used(tmp_path: Path) -> None:
    netrc_file = _netrc(tmp_path, f"default login anyone password {_SECRET}\n")

    setting = build_package_indexes({BUILD_INDEX_URL_ENV: _MIRROR, BUILD_NETRC_FILE_ENV: str(netrc_file)})

    assert (setting.main.username, setting.main.password) == (None, None)


def test_two_indexes_on_one_host_share_one_entry(tmp_path: Path) -> None:
    netrc_file = _netrc(tmp_path, f"machine mirror.example login sync password {_SECRET}\n")

    setting = build_package_indexes(
        {
            BUILD_INDEX_URL_ENV: "https://mirror.example/pypi/simple/",
            BUILD_EXTRA_INDEX_URLS_ENV: "https://mirror.example:8443/isolation/simple/",
            BUILD_NETRC_FILE_ENV: str(netrc_file),
        }
    )

    assert [(index.username, index.password) for index in setting.indexes] == [("sync", _SECRET), ("sync", _SECRET)]


def test_the_worker_reads_the_settings_into_its_build_environment(
    projection: ProductProjection, tmp_path: Path
) -> None:
    netrc_file = _netrc(tmp_path, f"machine mirror.example login sync password {_SECRET}\n")

    environment = worker_build_environment(
        projection,
        _WORKER,
        tmp_path / "scratch",
        {BUILD_INDEX_URL_ENV: _MIRROR, BUILD_NETRC_FILE_ENV: str(netrc_file), "HTTPS_PROXY": "http://proxy:3128"},
    )

    assert environment.setting.main.address == _MIRROR
    assert environment.setting.main.password == _SECRET
    assert environment.proxy == {"HTTPS_PROXY": "http://proxy:3128"}


# --- The values that are refused --------------------------------------------------------------------


def _refused_cases(tmp_path: Path) -> dict[str, tuple[str, dict[str, str]]]:
    missing = tmp_path / "no-such-netrc"
    broken = _netrc(tmp_path, "a-token-that-starts-no-entry mirror.example\n")
    directory = tmp_path / "a-directory"
    directory.mkdir()
    return {
        "not-https": (BUILD_INDEX_URL_ENV, {BUILD_INDEX_URL_ENV: "http://value-1a.example/simple/"}),
        "user": (BUILD_INDEX_URL_ENV, {BUILD_INDEX_URL_ENV: "https://value-1b@mirror.example/simple/"}),
        "password": (
            BUILD_EXTRA_INDEX_URLS_ENV,
            {BUILD_EXTRA_INDEX_URLS_ENV: "https://user:value-1c@mirror.example/simple/"},
        ),
        "query": (BUILD_EXTRA_INDEX_URLS_ENV, {BUILD_EXTRA_INDEX_URLS_ENV: "https://mirror.example/simple/?value-1d"}),
        "fragment": (BUILD_INDEX_URL_ENV, {BUILD_INDEX_URL_ENV: "https://mirror.example/simple/#value-1e"}),
        "named-twice": (
            BUILD_EXTRA_INDEX_URLS_ENV,
            {
                BUILD_INDEX_URL_ENV: "https://value-1f.example/simple/",
                BUILD_EXTRA_INDEX_URLS_ENV: "https://VALUE-1F.example/simple",
            },
        ),
        "extra-twice": (
            BUILD_EXTRA_INDEX_URLS_ENV,
            {BUILD_EXTRA_INDEX_URLS_ENV: "https://value-1g.example/simple/ https://value-1g.example/simple/"},
        ),
        "netrc-missing": (BUILD_NETRC_FILE_ENV, {BUILD_NETRC_FILE_ENV: str(missing)}),
        "netrc-directory": (BUILD_NETRC_FILE_ENV, {BUILD_NETRC_FILE_ENV: str(directory)}),
        "netrc-unparsable": (BUILD_NETRC_FILE_ENV, {BUILD_NETRC_FILE_ENV: str(broken)}),
    }


_CASES = (
    "not-https",
    "user",
    "password",
    "query",
    "fragment",
    "named-twice",
    "extra-twice",
    "netrc-missing",
    "netrc-directory",
    "netrc-unparsable",
)


@pytest.mark.parametrize("case", _CASES)
def test_a_refused_value_names_the_variable_and_not_the_value(tmp_path: Path, case: str) -> None:
    variable, environ = _refused_cases(tmp_path)[case]

    with pytest.raises(AdapterSettingsError) as raised:
        build_package_indexes(environ)

    assert variable in str(raised.value)
    for value in environ.values():
        assert value not in str(raised.value)


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root reads a file of mode 000")
def test_a_netrc_file_that_cannot_be_read_is_refused(tmp_path: Path) -> None:
    netrc_file = _netrc(tmp_path, f"machine mirror.example login sync password {_SECRET}\n")
    netrc_file.chmod(0)
    try:
        with pytest.raises(AdapterSettingsError, match=BUILD_NETRC_FILE_ENV):
            build_package_indexes({BUILD_NETRC_FILE_ENV: str(netrc_file)})
    finally:
        netrc_file.chmod(0o600)


@pytest.mark.parametrize("case", _CASES)
def test_a_refused_value_ends_the_job_that_the_worker_takes(
    projection: ProductProjection, tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    variable, environ = _refused_cases(tmp_path)[case]
    projection.create_build_job(
        NewBuildJob(
            build_job_id="build-1",
            source_kind="archive",
            reason="the settings of the build worker",
            requested_by="account-admin",
            archive_sha256="0" * 64,
        ),
        now=_T0,
    )

    with caplog.at_level(logging.INFO):
        job = run_worker_build_job("build-1", projection, _WORKER, tmp_path / "scratch", environ=environ)

    assert job is not None
    assert (job.state, job.cause, job.worker_identity) == ("failed", _CAUSE, _WORKER)
    assert variable in caplog.text
    for value in environ.values():
        assert value not in caplog.text
        assert value not in repr(job)
