"""`invoke adapters.publish-local`: the package index of the development stack (spec 031, FR-083, T178).

The build of a wheel is replaced by a builder that writes a small wheel with fixed bytes, so the tests
need neither `uv` nor the network. The index, the certificates and the second run are real.
"""

from __future__ import annotations

import hashlib
import re
import stat
import zipfile
from typing import TYPE_CHECKING

import pytest

from tasks import adapters

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

x509 = pytest.importorskip("cryptography.x509", reason="the certificates need the `cryptography` library")

# A ZIP entry records a time; a fixed one gives fixed bytes, as SOURCE_DATE_EPOCH does for `uv build`.
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
LINK = re.compile(r'<a href="\.\./\.\./files/(?P<file>[^"#]+)#sha256=(?P<sha256>[0-9a-f]{64})"')


def _project(root: Path, name: str) -> Path:
    project = root / "adapters" / name
    project.mkdir(parents=True)
    return project


def _wheel(output: Path, name: str, *, requires: tuple[str, ...] = ()) -> None:
    """Write the wheel `infrahub_sync_<name>-1.0.0-py3-none-any.whl` with fixed bytes."""
    distribution = f"infrahub_sync_{name}"
    metadata = "\n".join(
        [
            "Metadata-Version: 2.4",
            f"Name: infrahub-sync-{name}",
            "Version: 1.0.0",
            "Requires-Python: <3.14,>=3.10",
            *(f"Requires-Dist: {requirement}" for requirement in requires),
            "",
        ]
    )
    with zipfile.ZipFile(output / f"{distribution}-1.0.0-py3-none-any.whl", "w") as archive:
        archive.writestr(zipfile.ZipInfo(f"{distribution}/__init__.py", ZIP_TIME), f"NAME = {name!r}\n")
        archive.writestr(zipfile.ZipInfo(f"{distribution}-1.0.0.dist-info/METADATA", ZIP_TIME), metadata)


def _builder(
    requires: dict[str, tuple[str, ...]] | None = None, failing: frozenset[str] = frozenset()
) -> Callable[[Path, Path], str | None]:
    """A stand-in for `uv build --wheel`: one wheel for each project, or a failure for a name in `failing`."""

    def build(project: Path, output: Path) -> str | None:
        if project.name in failing:
            return "`uv build --wheel` failed: no backend"
        _wheel(output, project.name, requires=(requires or {}).get(project.name, ()))
        return None

    return build


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def projects(tmp_path: Path) -> list[Path]:
    return [_project(tmp_path, name) for name in ("netbox", "genericrestapi", "webex")]


def test_the_simple_index_lists_each_package(tmp_path: Path, projects: list[Path]) -> None:
    root = tmp_path / "package-index"

    result = adapters.publish_local_index(projects, _builder(), root=root)

    page = (root / "simple" / "index.html").read_text(encoding="utf-8")
    listed = re.findall(r'<a href="([^"]+)/">([^<]+)</a>', page)
    expected = ["infrahub-sync-genericrestapi", "infrahub-sync-netbox", "infrahub-sync-webex"]
    assert listed == [(name, name) for name in expected]
    assert sorted(path.name for path in (root / "simple").iterdir()) == sorted([*expected, "index.html"])
    assert [wheel.name for wheel in result.wheels] == [
        "infrahub_sync_genericrestapi-1.0.0-py3-none-any.whl",
        "infrahub_sync_netbox-1.0.0-py3-none-any.whl",
        "infrahub_sync_webex-1.0.0-py3-none-any.whl",
    ]
    assert result.skipped == ()


def test_each_link_carries_the_sha256_of_its_file(tmp_path: Path, projects: list[Path]) -> None:
    root = tmp_path / "package-index"

    adapters.publish_local_index(projects, _builder(), root=root)

    for name in ("genericrestapi", "netbox", "webex"):
        page = (root / "simple" / f"infrahub-sync-{name}" / "index.html").read_text(encoding="utf-8")
        links = [match.groupdict() for match in LINK.finditer(page)]
        assert links == [
            {
                "file": f"infrahub_sync_{name}-1.0.0-py3-none-any.whl",
                "sha256": hashlib.sha256((root / "files" / links[0]["file"]).read_bytes()).hexdigest(),
            }
        ]
        assert 'data-requires-python="&lt;3.14,&gt;=3.10"' in page


def test_a_second_run_writes_the_same_bytes(tmp_path: Path, projects: list[Path]) -> None:
    root = tmp_path / "package-index"
    adapters.publish_local_index(projects, _builder(), root=root)
    first = _snapshot(root)

    result = adapters.publish_local_index(projects, _builder(), root=root)

    assert _snapshot(root) == first
    assert result.certificates_created == ()


def test_a_project_that_does_not_build_or_requires_a_local_path_is_skipped(
    tmp_path: Path, projects: list[Path]
) -> None:
    root = tmp_path / "package-index"
    build = _builder(
        requires={"webex": ("infrahub-sync-genericrestapi @ file:///work/adapters/genericrestapi",)},
        failing=frozenset({"genericrestapi"}),
    )

    result = adapters.publish_local_index(projects, build, root=root)

    assert [wheel.name for wheel in result.wheels] == ["infrahub_sync_netbox-1.0.0-py3-none-any.whl"]
    assert [(project.name, project.reason) for project in result.skipped] == [
        ("genericrestapi", "`uv build --wheel` failed: no backend"),
        (
            "webex",
            "the wheel requires a path of this computer: "
            "infrahub-sync-genericrestapi @ file:///work/adapters/genericrestapi",
        ),
    ]
    assert sorted(path.name for path in (root / "files").iterdir()) == ["infrahub_sync_netbox-1.0.0-py3-none-any.whl"]


def test_a_package_of_an_earlier_run_that_is_gone_leaves_the_index(tmp_path: Path, projects: list[Path]) -> None:
    root = tmp_path / "package-index"
    adapters.publish_local_index(projects, _builder(), root=root)

    adapters.publish_local_index(projects[:1], _builder(), root=root)

    assert sorted(path.name for path in (root / "simple").iterdir()) == ["index.html", "infrahub-sync-netbox"]
    assert sorted(path.name for path in (root / "files").iterdir()) == ["infrahub_sync_netbox-1.0.0-py3-none-any.whl"]


def test_the_certificate_of_the_service_names_both_addresses_and_is_signed_by_the_authority(
    tmp_path: Path, projects: list[Path]
) -> None:
    root = tmp_path / "package-index"

    result = adapters.publish_local_index(projects, _builder(), root=root)

    layout = adapters.PackageIndexLayout(root)
    authority = x509.load_pem_x509_certificate(layout.ca_certificate.read_bytes())
    server = x509.load_pem_x509_certificate(layout.server_certificate.read_bytes())
    server.verify_directly_issued_by(authority)
    names = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == ["package-index", "localhost"]
    assert authority.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
    assert server.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    assert result.certificates_created == (
        "development certificate authority",
        "certificate of the package-index service",
    )


def test_the_folder_of_the_authority_holds_its_certificate_alone(tmp_path: Path, projects: list[Path]) -> None:
    """The Sync services refuse a CA folder that holds a private key; the keys stay elsewhere, readable by the owner."""
    root = tmp_path / "package-index"
    assert adapters.development_ca_directory(root) is None

    adapters.publish_local_index(projects, _builder(), root=root)

    layout = adapters.PackageIndexLayout(root)
    assert adapters.development_ca_directory(root) == layout.ca_certificates
    assert [path.name for path in layout.ca_certificates.iterdir()] == [adapters.CA_FILE_NAME]
    assert b"PRIVATE KEY" not in layout.ca_certificate.read_bytes()
    for key in (layout.ca_key, layout.server_key):
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert layout.ca_bundle.read_bytes().endswith(layout.ca_certificate.read_bytes())


def test_a_missing_certificate_of_the_service_is_created_again_with_the_same_authority(
    tmp_path: Path, projects: list[Path]
) -> None:
    root = tmp_path / "package-index"
    adapters.publish_local_index(projects, _builder(), root=root)
    layout = adapters.PackageIndexLayout(root)
    authority = layout.ca_certificate.read_bytes()
    layout.server_certificate.unlink()

    result = adapters.publish_local_index(projects, _builder(), root=root)

    assert result.certificates_created == ("certificate of the package-index service",)
    assert layout.ca_certificate.read_bytes() == authority
    x509.load_pem_x509_certificate(layout.server_certificate.read_bytes()).verify_directly_issued_by(
        x509.load_pem_x509_certificate(authority)
    )
