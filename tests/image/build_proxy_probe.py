"""Exercise the runtime image's pinned uv and git through a local HTTPS proxy."""

from __future__ import annotations

import subprocess  # noqa: S404 - fixed uv and git argument lists
from pathlib import Path
from tempfile import TemporaryDirectory

from infrahub_sync.adapter_files.git_source import git_environment
from infrahub_sync.adapter_files.worker_download import PackageIndex, uv_environment
from tests.adapter_files.connect_proxy import ConnectProxy
from tests.adapter_files.git_server import GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, make_wheel


def _run(arguments: list[str], environment: dict[str, str]) -> None:
    finished = subprocess.run(  # noqa: S603 - fixed uv and git argument lists
        arguments, env=environment, capture_output=True, text=True, timeout=30, check=False
    )
    assert finished.returncode == 0, finished.stderr


def main() -> None:
    """Check proxy routing, private CA trust and NO_PROXY with the programs in the image."""
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        authority = TestAuthority(root / "authority")
        bundle = root / "ca.pem"
        bundle.write_bytes(authority.ca_pem)
        wheel = make_wheel(root, "alpha-lib", "1.0.0")
        repository = TestRepository(root / "repositories")
        repository.commit({"README.md": b"proxy check\n"})

        with ConnectProxy() as proxy, PackageIndexServer(authority, host="localhost") as index:
            index.add(wheel)
            _run(
                [
                    "/usr/local/bin/uv",
                    "pip",
                    "install",
                    "--no-config",
                    "--python",
                    "/usr/local/bin/python",
                    "--target",
                    str(root / "libraries"),
                    "--cache-dir",
                    str(root / "cache"),
                    "--only-binary",
                    ":all:",
                    "--no-deps",
                    "--default-index",
                    f"build={index.address}",
                    "alpha-lib==1.0.0",
                ],
                uv_environment(PackageIndex(index.address), bundle, proxy={"HTTPS_PROXY": proxy.address}),
            )
            assert set(proxy.hosts) == {index.base.removeprefix("https://")}, proxy.hosts

            proxy.hosts.clear()
            _run(
                [
                    "/usr/local/bin/uv",
                    "pip",
                    "install",
                    "--no-config",
                    "--python",
                    "/usr/local/bin/python",
                    "--target",
                    str(root / "direct"),
                    "--cache-dir",
                    str(root / "direct-cache"),
                    "--only-binary",
                    ":all:",
                    "--no-deps",
                    "--default-index",
                    f"build={index.address}",
                    "alpha-lib==1.0.0",
                ],
                uv_environment(
                    PackageIndex(index.address),
                    bundle,
                    proxy={"HTTPS_PROXY": proxy.address, "NO_PROXY": "localhost"},
                ),
            )
            assert proxy.hosts == []

        with ConnectProxy() as proxy, GitServer(authority, repository.root) as server:
            address = server.address()
            _run(
                ["git", "ls-remote", address, "HEAD"],
                git_environment(
                    address,
                    None,
                    program="/usr/bin/git",
                    home=root,
                    ca_bundle=bundle,
                    proxy={"HTTPS_PROXY": proxy.address},
                ),
            )
            assert set(proxy.hosts) == {address.removeprefix("https://").split("/", 1)[0]}

            proxy.hosts.clear()
            _run(
                ["git", "ls-remote", address, "HEAD"],
                git_environment(
                    address,
                    None,
                    program="/usr/bin/git",
                    home=root,
                    ca_bundle=bundle,
                    proxy={"HTTPS_PROXY": proxy.address, "NO_PROXY": "127.0.0.1"},
                ),
            )
            assert proxy.hosts == []


if __name__ == "__main__":
    main()
