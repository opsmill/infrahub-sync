"""The download step of the one build code (spec 031, T153; FR-065, FR-066, FR-068, FR-069, FR-073; critique E6).

Each index is a directory served over HTTPS on 127.0.0.1 or ``localhost`` by a thread of the test,
with a certificate of a test certificate authority; nothing reaches another computer. The tests run
the ``uv`` on the path, or the program that ``INFRAHUB_SYNC_TEST_UV`` names (the image pins 0.9.7).
"""

from __future__ import annotations

import base64
import importlib.util
import inspect
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

# The local HTTPS index of the tests makes its certificates with `cryptography`, a library of the service profile.
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files.build_network import PROXY_VARIABLES, proxy_environment, proxy_secret_values
from infrahub_sync.adapter_files.git_runtime import prepare_directory
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.loading import AdapterLoadSettings
from infrahub_sync.adapter_files.lock import LockedPackage, read_lock
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.worker_download import (
    PASSWORD_VARIABLE,
    USERNAME_VARIABLE,
    DownloadError,
    PackageIndex,
    PackageIndexSetting,
    download_libraries,
    python_platform,
    uv_environment,
)
from infrahub_sync.service.worker_install import adapter_load_settings, install_version

from .connect_proxy import ConnectProxy
from .package_index import (
    LockedLibrary,
    PackageIndexServer,
    TestAuthority,
    lock_text,
    make_wheel,
    sha256_of,
    unused_address,
)

_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
pytestmark = [
    pytest.mark.skipif(_UV is None, reason="the download step runs the program uv"),
    pytest.mark.skipif(
        sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
        reason="reading a lock needs tomllib (Python 3.11) or tomli",
    ),
]

_PROVIDED = packaged_provided_libraries()
_TARGET = target_of(_PROVIDED, "x86_64")
_OTHER_INDEX = "https://pypi.org/simple"


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="bundle")
def _bundle(authority: TestAuthority, tmp_path: Path) -> Path:
    """The trust bundle of a worker whose CA mount holds the test certificate authority."""
    return authority.bundle(tmp_path / "ca-bundle.pem")


def _packages(*libraries: LockedLibrary) -> tuple[LockedPackage, ...]:
    lock = read_lock(lock_text("infrahub-sync-test", "1.0.0", libraries), "infrahub-sync-test")
    return lock.libraries(_PROVIDED.versions, _TARGET)


def _download(tmp_path: Path, packages: tuple[LockedPackage, ...], setting: PackageIndexSetting, **kwargs: Any) -> Path:  # noqa: ANN401
    step = tmp_path / "step"
    step.mkdir()
    return download_libraries(
        packages,
        target=kwargs.pop("target", _TARGET),
        setting=setting,
        directory=step,
        deadline=kwargs.pop("deadline", Deadline.after(120)),
        uv=kwargs.pop("uv", _UV),
        **kwargs,
    )


def _wheel(directory: Path, name: str, version: str, **kwargs: Any) -> Path:  # noqa: ANN401
    directory.mkdir(exist_ok=True)
    return make_wheel(directory, name, version, **kwargs)


def _basic(username: str, password: str) -> str:
    """The ``Authorization`` value an index receives for a username and a password.

    Computed and not written out: a written value reads as a real credential to a secret scanner.
    """
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


def _installed(libraries: Path) -> set[str]:
    return {path.name for path in libraries.iterdir() if path.name.endswith(".dist-info")}


# --- The arguments and the environment of uv ---------------------------------------------------------


def test_the_platform_of_uv_names_the_c_library_of_the_image() -> None:
    assert python_platform(_TARGET) == f"x86_64-manylinux_{_PROVIDED.glibc_version.replace('.', '_')}"


def test_the_environment_of_uv_holds_only_the_certificates_the_proxy_and_the_values_of_its_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index = PackageIndex("https://mirror.example/simple/", username="sync", password="mirror-password")  # noqa: S106
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", "a-setting-of-the-worker")
    caller = {
        "HTTPS_PROXY": "http://proxy.example:3128",
        "http_proxy": "http://proxy.example:3129",
        "NO_PROXY": "sync-api,object-store",
        "no_proxy": "localhost",
        "ALL_PROXY": "socks5://proxy.example:1080",
        "all_proxy": "socks5://proxy.example:1081",
        "INFRAHUB_SYNC_WORKER_TOKEN": "a-setting-of-the-worker",
        "PATH": "/usr/bin",
    }

    environment = uv_environment(index, tmp_path / "bundle.pem", proxy=proxy_environment(caller))

    assert environment == {
        "SSL_CERT_FILE": str(tmp_path / "bundle.pem"),
        USERNAME_VARIABLE: "sync",
        PASSWORD_VARIABLE: "mirror-password",
        "HTTPS_PROXY": "http://proxy.example:3128",
        "http_proxy": "http://proxy.example:3129",
        "NO_PROXY": "sync-api,object-store",
        "no_proxy": "localhost",
    }
    assert not uv_environment(PackageIndex("https://pypi.org/simple/"), None)
    assert "mirror-password" not in repr(index)


def test_the_proxy_variables_are_the_six_standard_ones() -> None:
    assert PROXY_VARIABLES == ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
    assert proxy_environment({"ALL_PROXY": "socks5://proxy:1080", "HOME": "/root"}) == {}


def test_the_password_of_a_proxy_is_a_secret_value() -> None:
    values = proxy_secret_values(
        {"HTTPS_PROXY": "http://proxy-user:pa%40ss-7e1d@proxy.example:3128", "NO_PROXY": "localhost"}
    )

    assert "http://proxy-user:pa%40ss-7e1d@proxy.example:3128" in values
    assert {"proxy-user:pa%40ss-7e1d", "pa%40ss-7e1d", "pa@ss-7e1d"} <= set(values)
    assert "localhost" not in values
    assert "proxy-user" not in values


# --- Installs ------------------------------------------------------------------------------------------


def test_a_locked_wheel_installs_from_an_index_with_a_test_authority_certificate(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    with PackageIndexServer(authority) as index:
        index.add(wheel)
        packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

        libraries = _download(tmp_path, packages, PackageIndexSetting(PackageIndex(index.address)), ca_bundle=bundle)

    assert _installed(libraries) == {"alpha_lib-1.0.0.dist-info"}
    assert (libraries / "alpha_lib" / "__init__.py").is_file()


def test_an_index_whose_certificate_is_not_trusted_is_unavailable(authority: TestAuthority, tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    with PackageIndexServer(authority) as index:
        index.add(wheel)
        packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

        with pytest.raises(DownloadError) as raised:
            _download(tmp_path, packages, PackageIndexSetting(PackageIndex(index.address)), ca_bundle=None)

    assert raised.value.code == "adapter-package-index-unavailable"
    assert raised.value.address == index.address


def test_a_wheel_with_another_sha256_is_refused(authority: TestAuthority, bundle: Path, tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    # A wheel of the same name and version, with other content: the index serves it instead.
    served = _wheel(tmp_path / "served", "alpha-lib", "1.0.0", files={"alpha_lib/__init__.py": b"VALUE = 2\n"})
    with PackageIndexServer(authority) as index:
        index.add(wheel, content=served.read_bytes())
        packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

        with pytest.raises(DownloadError) as raised:
            _download(tmp_path, packages, PackageIndexSetting(PackageIndex(index.address)), ca_bundle=bundle)

    assert raised.value.code == "adapter-library-hash-mismatch"
    assert (raised.value.library, raised.value.version) == ("alpha-lib", "1.0.0")


def test_a_library_with_a_source_distribution_only_is_refused_before_uv_runs(tmp_path: Path) -> None:
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", sdist=True))

    with pytest.raises(DownloadError) as raised:
        _download(tmp_path, packages, PackageIndexSetting(PackageIndex(unused_address())))

    assert raised.value.code == "adapter-library-no-wheel"
    assert "alpha-lib 1.0.0" in str(raised.value)
    assert not (tmp_path / "step" / "cache").exists()


def test_a_wheel_with_no_sha256_in_the_lock_is_refused(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, None),)))

    with pytest.raises(DownloadError) as raised:
        _download(tmp_path, packages, PackageIndexSetting(PackageIndex(unused_address())))

    assert raised.value.code == "adapter-library-no-hash"


def test_an_index_that_cannot_be_reached_is_unavailable(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    address = unused_address()
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with pytest.raises(DownloadError) as raised:
        _download(tmp_path, packages, PackageIndexSetting(PackageIndex(address)))

    assert raised.value.code == "adapter-package-index-unavailable"
    assert address in str(raised.value)


def test_a_version_that_only_an_additional_index_holds_comes_from_it(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    locked = _wheel(tmp_path / "isolation", "beta-lib", "2.0.0+isolation")
    public = _wheel(tmp_path / "public", "beta-lib", "2.0.0")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        main.add(public)
        additional.add(locked)
        # The lock names an index that is not in the setting, so the main index is read first.
        packages = _packages(
            LockedLibrary("beta-lib", "2.0.0+isolation", index=_OTHER_INDEX, wheels=((locked, sha256_of(locked)),))
        )
        setting = PackageIndexSetting(PackageIndex(main.address), (PackageIndex(additional.address),))

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert _installed(libraries) == {"beta_lib-2.0.0+isolation.dist-info"}
    assert any(seen.path == "/files/beta_lib-2.0.0+isolation-py3-none-any.whl" for seen in additional.seen)


def test_the_index_that_the_lock_names_is_read_when_it_is_in_the_setting(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    locked = _wheel(tmp_path / "isolation", "beta-lib", "2.0.0+isolation")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        additional.add(locked)
        # The lock writes the address without the last slash; the setting with it.
        packages = _packages(
            LockedLibrary(
                "beta-lib",
                "2.0.0+isolation",
                index=additional.address.rstrip("/"),
                wheels=((locked, sha256_of(locked)),),
            )
        )
        setting = PackageIndexSetting(PackageIndex(main.address), (PackageIndex(additional.address),))

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert _installed(libraries) == {"beta_lib-2.0.0+isolation.dist-info"}
    assert not main.seen, "the main index is not read for a library whose lock names the additional index"


def test_a_locked_version_on_the_main_index_comes_from_it_when_an_additional_index_holds_others(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    locked = _wheel(tmp_path / "public", "gamma-lib", "1.2.0")
    other = _wheel(tmp_path / "other", "gamma-lib", "9.0.0")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        main.add(locked)
        additional.add(other)
        packages = _packages(
            LockedLibrary("gamma-lib", "1.2.0", index=_OTHER_INDEX, wheels=((locked, sha256_of(locked)),))
        )
        setting = PackageIndexSetting(PackageIndex(main.address), (PackageIndex(additional.address),))

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert _installed(libraries) == {"gamma_lib-1.2.0.dist-info"}
    assert not additional.seen, "the additional index is not read when the main index holds the locked file"


def test_a_library_that_no_index_holds_has_no_wheel(authority: TestAuthority, bundle: Path, tmp_path: Path) -> None:
    locked = _wheel(tmp_path / "wheels", "delta-lib", "3.0.0")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        main.add_project("delta-lib")
        packages = _packages(
            LockedLibrary("delta-lib", "3.0.0", index=_OTHER_INDEX, wheels=((locked, sha256_of(locked)),))
        )
        setting = PackageIndexSetting(PackageIndex(main.address), (PackageIndex(additional.address),))

        with pytest.raises(DownloadError) as raised:
            _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert raised.value.code == "adapter-library-no-wheel"
    assert (raised.value.library, raised.value.version) == ("delta-lib", "3.0.0")


def test_libraries_of_two_indexes_install_into_one_directory(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    alpha = _wheel(tmp_path / "public", "alpha-lib", "1.0.0")
    gamma = _wheel(tmp_path / "public", "gamma-lib", "1.2.0")
    beta = _wheel(tmp_path / "isolation", "beta-lib", "2.0.0+isolation")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        main.add(alpha)
        main.add(gamma)
        additional.add(beta)
        packages = _packages(
            LockedLibrary("alpha-lib", "1.0.0", index=_OTHER_INDEX, wheels=((alpha, sha256_of(alpha)),)),
            LockedLibrary("beta-lib", "2.0.0+isolation", index=_OTHER_INDEX, wheels=((beta, sha256_of(beta)),)),
            LockedLibrary("gamma-lib", "1.2.0", index=_OTHER_INDEX, wheels=((gamma, sha256_of(gamma)),)),
        )
        setting = PackageIndexSetting(PackageIndex(main.address), (PackageIndex(additional.address),))

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert _installed(libraries) == {
        "alpha_lib-1.0.0.dist-info",
        "beta_lib-2.0.0+isolation.dist-info",
        "gamma_lib-1.2.0.dist-info",
    }


def test_a_target_other_than_the_computer_installs_its_compiled_wheel(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    machine = "aarch64" if _TARGET.machine == "x86_64" else "x86_64"
    target = target_of(_PROVIDED, machine)
    # A Windows target is never this computer either; a Linux wheel of the other processor is enough here.
    compiled = _wheel(
        tmp_path / "wheels",
        "epsilon-lib",
        "1.0.0",
        tag=f"{target.python_tag}-{target.python_tag}-manylinux_2_17_{machine}",
        files={"epsilon_lib/__init__.py": b"", f"epsilon_lib/_speedups.{target.python_tag}.so": b"\x7fELF"},
    )
    with PackageIndexServer(authority) as index:
        index.add(compiled)
        lock = read_lock(
            lock_text(
                "infrahub-sync-test",
                "1.0.0",
                (LockedLibrary("epsilon-lib", "1.0.0", wheels=((compiled, sha256_of(compiled)),)),),
            ),
            "infrahub-sync-test",
        )
        packages = lock.libraries(_PROVIDED.versions, target)

        libraries = _download(
            tmp_path, packages, PackageIndexSetting(PackageIndex(index.address)), ca_bundle=bundle, target=target
        )

    assert (libraries / "epsilon_lib" / f"_speedups.{target.python_tag}.so").is_file()


def test_the_values_of_each_index_reach_its_own_host_only(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    alpha = _wheel(tmp_path / "public", "alpha-lib", "1.0.0")
    beta = _wheel(tmp_path / "isolation", "beta-lib", "2.0.0+isolation")
    with (
        PackageIndexServer(authority, host="localhost") as file_host,
        PackageIndexServer(authority, credentials=("main-user", "main-password"), file_host=file_host) as main,
        PackageIndexServer(authority, host="localhost", credentials=("extra-user", "extra-password")) as additional,
    ):
        main.add(alpha)
        additional.add(beta)
        packages = _packages(
            LockedLibrary("alpha-lib", "1.0.0", index=_OTHER_INDEX, wheels=((alpha, sha256_of(alpha)),)),
            LockedLibrary(
                "beta-lib",
                "2.0.0+isolation",
                index=additional.address,
                wheels=((beta, sha256_of(beta)),),
            ),
        )
        setting = PackageIndexSetting(
            PackageIndex(main.address, "main-user", "main-password"),
            (PackageIndex(additional.address, "extra-user", "extra-password"),),
        )

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert _installed(libraries) == {"alpha_lib-1.0.0.dist-info", "beta_lib-2.0.0+isolation.dist-info"}
    main_values = {seen.authorization for seen in main.seen}
    extra_values = {seen.authorization for seen in additional.seen}
    assert main_values - {None} == {_basic("main-user", "main-password")}
    assert extra_values - {None} == {_basic("extra-user", "extra-password")}
    assert file_host.seen, "the main index names its files on another host"
    assert {seen.authorization for seen in file_host.seen} == {None}
    step = tmp_path / "step"
    for path in step.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert b"main-password" not in content
            assert b"extra-password" not in content


def test_a_refused_password_is_unavailable_and_the_output_holds_no_value(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    alpha = _wheel(tmp_path / "public", "alpha-lib", "1.0.0")
    with PackageIndexServer(authority, credentials=("main-user", "the-right-password")) as main:
        main.add(alpha)
        packages = _packages(
            LockedLibrary("alpha-lib", "1.0.0", index=_OTHER_INDEX, wheels=((alpha, sha256_of(alpha)),))
        )
        setting = PackageIndexSetting(PackageIndex(main.address, "main-user", "a-wrong-password"))

        with pytest.raises(DownloadError) as raised:
            _download(tmp_path, packages, setting, ca_bundle=bundle)

    assert raised.value.code == "adapter-package-index-unavailable"
    assert "a-wrong-password" not in str(raised.value)
    assert "a-wrong-password" not in raised.value.detail
    assert "main-user" not in raised.value.detail


def test_each_install_downloads_into_the_cache_of_its_own_directory_and_never_offline(tmp_path: Path) -> None:
    """A cache that another process can write is never installed from: ``uv`` does not hash its files again.

    A program in place of ``uv`` records its arguments, so the test reads the one command that the
    step runs.
    """
    calls = tmp_path / "calls.jsonl"
    program = tmp_path / "fake-uv"
    program.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({str(calls)!r}, 'a', encoding='utf-8') as file:\n"
        "    file.write(json.dumps(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    program.chmod(0o755)
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    _download(tmp_path, packages, PackageIndexSetting(PackageIndex(unused_address())), uv=str(program))

    commands = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]
    assert len(commands) == 1
    (command,) = commands
    assert command[command.index("--cache-dir") + 1] == str(tmp_path / "step" / "cache")
    assert "--offline" not in command
    assert "--require-hashes" in command


@pytest.mark.parametrize(
    ("function", "name"),
    [
        pytest.param(download_libraries, "download_libraries", id="download-step"),
        pytest.param(prepare_directory, "prepare_directory", id="git-runtime"),
        pytest.param(install_version, "install_version", id="worker-install"),
        pytest.param(AdapterLoadSettings, "AdapterLoadSettings", id="load-settings"),
        pytest.param(adapter_load_settings, "adapter_load_settings", id="worker-load-settings"),
    ],
)
def test_no_install_takes_a_shared_cache_directory(function: object, name: str) -> None:
    parameters = inspect.signature(function).parameters  # ty: ignore[invalid-argument-type]
    assert not [parameter for parameter in parameters if "cache" in parameter], name


def test_a_passed_time_limit_ends_the_step(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with pytest.raises(DownloadError) as raised:
        _download(tmp_path, packages, PackageIndexSetting(PackageIndex(unused_address())), deadline=Deadline(0.0))

    assert raised.value.code == "adapter-build-timeout"


# --- The proxy (FR-073a, SC-018) -----------------------------------------------------------------------


def _alpha(tmp_path: Path, index: PackageIndexServer) -> tuple[LockedPackage, ...]:
    alpha = _wheel(tmp_path / "public", "alpha-lib", "1.0.0")
    index.add(alpha)
    return _packages(LockedLibrary("alpha-lib", "1.0.0", index=_OTHER_INDEX, wheels=((alpha, sha256_of(alpha)),)))


def test_uv_reaches_the_index_through_the_proxy_and_trusts_it_through_the_bundle_only(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    with ConnectProxy() as proxy, PackageIndexServer(authority, host="localhost") as index:
        packages = _alpha(tmp_path, index)
        port = index.base.rsplit(":", 1)[1]

        libraries = _download(
            tmp_path,
            packages,
            PackageIndexSetting(PackageIndex(index.address)),
            ca_bundle=bundle,
            proxy={"HTTPS_PROXY": proxy.address},
        )
        assert _installed(libraries) == {"alpha_lib-1.0.0.dist-info"}
        assert set(proxy.hosts) == {f"localhost:{port}"}

        # Without the bundle, the certificate of the test authority is not trusted through the proxy either.
        shutil.rmtree(tmp_path / "step")
        with pytest.raises(DownloadError) as raised:
            _download(
                tmp_path,
                packages,
                PackageIndexSetting(PackageIndex(index.address)),
                ca_bundle=None,
                proxy={"HTTPS_PROXY": proxy.address},
            )
    assert raised.value.code == "adapter-package-index-unavailable"


def test_a_host_in_no_proxy_is_reached_without_the_proxy(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    with ConnectProxy() as proxy, PackageIndexServer(authority, host="localhost") as index:
        packages = _alpha(tmp_path, index)

        libraries = _download(
            tmp_path,
            packages,
            PackageIndexSetting(PackageIndex(index.address)),
            ca_bundle=bundle,
            proxy={"HTTPS_PROXY": proxy.address, "NO_PROXY": "localhost"},
        )

    assert _installed(libraries) == {"alpha_lib-1.0.0.dist-info"}
    assert proxy.hosts == []


def test_the_password_of_an_index_reaches_only_its_host_through_the_proxy(
    authority: TestAuthority, bundle: Path, tmp_path: Path
) -> None:
    alpha = _wheel(tmp_path / "public", "alpha-lib", "1.0.0")
    with (
        ConnectProxy() as proxy,
        PackageIndexServer(authority, host="localhost") as file_host,
        PackageIndexServer(
            authority, host="localhost", credentials=("main-user", "main-password"), file_host=file_host
        ) as main,
    ):
        main.add(alpha)
        packages = _packages(
            LockedLibrary("alpha-lib", "1.0.0", index=_OTHER_INDEX, wheels=((alpha, sha256_of(alpha)),))
        )
        setting = PackageIndexSetting(PackageIndex(main.address, "main-user", "main-password"))

        libraries = _download(tmp_path, packages, setting, ca_bundle=bundle, proxy={"https_proxy": proxy.address})

    assert _installed(libraries) == {"alpha_lib-1.0.0.dist-info"}
    assert {seen.authorization for seen in main.seen} - {None} == {_basic("main-user", "main-password")}
    assert {seen.authorization for seen in file_host.seen} == {None}
    assert len(set(proxy.hosts)) == 2, "both hosts are reached through the proxy"
    assert set(proxy.proxy_authorizations) == {None}


def test_a_proxy_address_with_a_password_is_in_no_error_and_no_output(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "wheels", "alpha-lib", "1.0.0")
    packages = _packages(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))
    with ConnectProxy() as proxy:
        # The proxy answers 502 for an index that nothing listens on.
        address = proxy.address_with("proxy-user", "proxy-password-3f9a")

        with pytest.raises(DownloadError) as raised:
            _download(
                tmp_path, packages, PackageIndexSetting(PackageIndex(unused_address())), proxy={"HTTPS_PROXY": address}
            )

    assert proxy.hosts, "uv reached the proxy"
    assert raised.value.code == "adapter-package-index-unavailable"
    for text in (str(raised.value), raised.value.detail):
        assert "proxy-password-3f9a" not in text
        assert address not in text
