"""Tasks for adapter files: the libraries that Sync provides, and the adapter files of the image.

`invoke adapters.provided-libraries` writes `infrahub_sync/provided_libraries.json`
(`dev/specs/031-registered-adapters/contracts/adapter-file.md`). The list is the service profile of
`uv.lock`, installed for the Sync image (Linux, CPython 3.13) into a temporary directory. It is not
read from the environment of the developer: on another operating system or Python version the
markers of the lock select other distributions.

`invoke adapters.lock` runs `uv lock` in each adapter project under `adapters/`, with each library
that Sync provides held at the version that `provided_libraries.json` states. Each lock records the
version and the requirements of `infrahub-sync`, which it reads from the repository root. The build of
an adapter file installs the versions that the lock of its project records, and refuses a lock that
does not agree with the project or with the repository root.

`invoke adapters.build-all --output DIRECTORY` builds the adapter file of each adapter project under
`adapters/` and writes `DIRECTORY/image_adapters.json`, the list of the files. The image build
writes that list to `/opt/infrahub-sync/image_adapters.json`, where a start reads it.
`infrahub_sync/adapter_files/image.py` holds the build; `development/Dockerfile` runs the same
module, because the Sync image does not hold `invoke`.

`invoke adapters.publish-local` builds the wheel of each adapter project under `adapters/`, the
package `infrahub-sync-<name>` (FR-077), and writes the wheels with a simple index (PEP 503) into
`development/package-index/`, which the `package-index` service of the development stack serves
(FR-083). It also creates the development certificate authority and the certificate of that service
when they are missing. Nothing leaves the computer. The layout of the folder:

- `simple/index.html` and `simple/<package>/index.html`: the index, with the SHA-256 of each file.
- `files/`: the wheels.
- `tls/server.pem` and `tls/server.key`: the certificate of the service, for the names
  `package-index` and `localhost`, and its key.
- `private/ca.key`: the key of the development certificate authority. No service mounts it.
- `ca-certificates/infrahub-sync-development-ca.pem`: the certificate authority alone, the folder
  that the development tasks give the Sync services as `INFRAHUB_SYNC_CA_CERTIFICATES`.
- `ca.pem`: the bundle that an author names in `SSL_CERT_FILE` to lock a project against
  `https://localhost:8443/simple/`.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import html
import ipaddress
import json
import os
import re
import shlex
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from email.parser import HeaderParser
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from invoke import Context, task
from packaging.utils import canonicalize_name, parse_wheel_filename

from infrahub_sync.adapter_files.build import AdapterBuildError
from infrahub_sync.adapter_files.image import URLLIB3_FUTURE_ISOLATION_INDEX, build_image_adapter_files
from infrahub_sync.adapter_files.libraries import top_level_name
from infrahub_sync.adapter_files.names import IMAGE_ADAPTERS_FILE_NAME

from .utils import REPO_BASE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PROVIDED_LIBRARIES_PATH: Final = REPO_BASE / "infrahub_sync" / "provided_libraries.json"
ADAPTER_PROJECTS_PATH: Final = REPO_BASE / "adapters"
PACKAGE_INDEX_PATH: Final = REPO_BASE / "development" / "package-index"
# The variable of the development Compose file that names the folder of certificate authorities the
# Sync services trust.
CA_CERTIFICATES_VARIABLE: Final = "INFRAHUB_SYNC_CA_CERTIFICATES"
# 1980-01-01T00:00:00Z, the earliest time a ZIP file records: every wheel of one source has the same bytes.
SOURCE_DATE_EPOCH: Final = "315532800"

# The Sync image is `python:3.13-slim-bookworm` (`development/Dockerfile`), published for two
# processor types. Debian bookworm has version 2.36 of the GNU C library.
IMAGE_PYTHON_VERSION: Final = "3.13"
IMAGE_PYTHON_TAG: Final = "cp313"
IMAGE_GLIBC_VERSION: Final = "2.36"
IMAGE_MACHINES: Final = ("x86_64", "aarch64")
# The oldest C library that `uv` selects binary distributions for. It is older than the one of the
# image, so every distribution that is selected loads in the image.
_INSTALL_PLATFORM: Final = "{machine}-manylinux_2_28"
# `uv pip install --target` writes console scripts and C headers below these two names. In the
# image they are outside the directory that Python imports from.
_NOT_IMPORTED: Final = frozenset({"bin", "include"})
_PROJECT_VERSION = re.compile(r'^version = "([^"]+)"$', re.MULTILINE)


def service_profile_requirements(context: Context, output: Path) -> None:
    """Write the pinned requirements of the service profile of `uv.lock` to `output`.

    The command reads the lock only: `--frozen` does not resolve again and `--offline` does not
    use the network.
    """
    context.run(
        "uv export --frozen --offline --extra service --no-dev --no-emit-project --no-hashes "
        f"--project {shlex.quote(str(REPO_BASE))} -o {shlex.quote(str(output))}",
        hide="out",
    )


def _module_name(path: str) -> str | None:
    """Return the top-level name that `path` gives when Python can import it, or `None`.

    A directory such as `psycopg_binary.libs` holds shared libraries under names that differ for
    each processor type. Its name is not an identifier, so no import statement reaches it.
    """
    name = top_level_name(path)
    if name is None or not name.isidentifier() or name in _NOT_IMPORTED:
        return None
    return name


def provided_libraries_document(site: Path, *, sync_version: str) -> dict[str, Any]:
    """Return the content of `provided_libraries.json` for the libraries installed in `site`.

    Each library has its name, its version and its top-level module names, read from its `RECORD`.
    A name is a namespace package when no library of `site` installs `<name>/__init__.py` or the
    module `<name>`; the paths that the library installs below it are then listed.
    """
    installed: dict[str, tuple[str, list[str]]] = {}
    for directory in sorted(site.glob("*.dist-info")):
        metadata = HeaderParser().parsestr((directory / "METADATA").read_text(encoding="utf-8"))
        with (directory / "RECORD").open(encoding="utf-8", newline="") as record:
            paths = [row[0] for row in csv.reader(record) if row]
        installed[canonicalize_name(metadata["Name"])] = (metadata["Version"], paths)

    regular = {
        name
        for _, paths in installed.values()
        for path in paths
        if (name := _module_name(path)) is not None and ("/" not in path or path == f"{name}/__init__.py")
    }
    libraries = []
    for library in sorted(installed):
        version, paths = installed[library]
        below: dict[str, list[str]] = {}
        for path in paths:
            name = _module_name(path)
            if name is not None:
                below.setdefault(name, []).append(path)
        modules: list[dict[str, Any]] = []
        for name in sorted(below):
            if name in regular:
                modules.append({"name": name, "namespace": False})
            else:
                modules.append({"name": name, "namespace": True, "paths": sorted(below[name])})
        libraries.append({"name": library, "version": version, "modules": modules})
    return {
        "sync_version": sync_version,
        "python_tag": IMAGE_PYTHON_TAG,
        "python_version": IMAGE_PYTHON_VERSION,
        "glibc_version": IMAGE_GLIBC_VERSION,
        "libraries": libraries,
    }


@task(name="provided-libraries")
def provided_libraries(context: Context) -> None:
    """Write infrahub_sync/provided_libraries.json from the service profile of uv.lock.

    Installs the profile for Linux and CPython 3.13, once for each processor type of the image,
    into a temporary directory. Needs access to the package index. Stops when the two processor
    types do not give the same list.
    """
    match = _PROJECT_VERSION.search((REPO_BASE / "pyproject.toml").read_text(encoding="utf-8"))
    if match is None:
        msg = "pyproject.toml states no version"
        raise SystemExit(msg)
    documents: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as temporary:
        requirements = Path(temporary) / "service-requirements.txt"
        service_profile_requirements(context, requirements)
        for machine in IMAGE_MACHINES:
            site = Path(temporary) / f"site-{machine}"
            context.run(
                f"uv pip install --target {shlex.quote(str(site))} --python-version {IMAGE_PYTHON_VERSION} "
                f"--python-platform {_INSTALL_PLATFORM.format(machine=machine)} "
                f"--only-binary :all: --no-deps -r {shlex.quote(str(requirements))}",
                hide="both",
            )
            documents.append(provided_libraries_document(site, sync_version=match[1]))
    if len({json.dumps(document, sort_keys=True) for document in documents}) != 1:
        msg = f"the processor types {', '.join(IMAGE_MACHINES)} do not give the same provided libraries"
        raise SystemExit(msg)
    PROVIDED_LIBRARIES_PATH.write_text(json.dumps(documents[0], indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {PROVIDED_LIBRARIES_PATH.relative_to(REPO_BASE)}: {len(documents[0]['libraries'])} libraries")


def adapter_projects() -> list[Path]:
    """Every adapter project under adapters/: each directory there that holds a pyproject.toml, by name."""
    return sorted(path.parent for path in ADAPTER_PROJECTS_PATH.glob("*/pyproject.toml"))


def provided_library_pins(path: Path | None = None) -> list[str]:
    """Return `<name>==<version>` for each library that `provided_libraries.json` (or `path`) states, by name."""
    document = json.loads((path or PROVIDED_LIBRARIES_PATH).read_text(encoding="utf-8"))
    return [f"{library['name']}=={library['version']}" for library in document["libraries"]]


def lock_command(pins: Sequence[str]) -> str:
    """Return the `uv lock` command that holds each library of `pins` at its version.

    `--upgrade-package <name>==<version>` sets the version of that library for this run of `uv lock`
    only: the lock records the version, and the project records no constraint, so `uv sync --locked`
    without the option still accepts the lock. A requirement of the project that the version cannot
    meet stops `uv lock` with an error.
    """
    return " ".join(["uv lock", *(f"--upgrade-package {shlex.quote(pin)}" for pin in pins)])


@task(name="lock")
def lock(context: Context) -> None:
    """Run `uv lock` in each project under adapters/, with each library that Sync provides at its version.

    The lock of an adapter project records the version and the requirements of `infrahub-sync`, which
    it reads from the repository root. A change of either at the root makes every adapter lock stale.
    `uv sync --locked` in the `adapters` job of CI then fails, and so does the build of each adapter
    file (`adapters build`, `adapters.build-all` and the build of the Sync image).

    Each lock holds each library that Sync provides at the version that
    `infrahub_sync/provided_libraries.json` states (spec 031, FR-048a), so that the tests of a project
    run against the versions of the Sync image. Run `adapters.provided-libraries` first after a change
    of `uv.lock`; `tests/test_provided_libraries.py` fails when a project lock holds another version.
    Needs access to the package index for what the uv cache does not hold.
    """
    command = lock_command(provided_library_pins())
    for project in adapter_projects():
        with context.cd(str(project)):
            context.run(command)
        print(f"Locked {project.relative_to(REPO_BASE)}")


@task(
    name="build-all",
    help={
        "output": "The directory that the adapter files are written into.",
        "platform": "linux_x86_64 or linux_aarch64. Default: the processor type of this computer.",
    },
)
def build_all(context: Context, output: str, platform: str | None = None) -> None:
    """Build the adapter file of each project under adapters/ and write image_adapters.json into the output.

    The one build code of a worker builds each file (FR-081), as the stage `adapter-files` of the image
    does: the public Python Package Index is the main index, and the isolation index of
    `urllib3-future` an additional index (FR-082). Each file gets a development version that holds the
    first eight characters of a SHA-256 of its content, and carries the versions that the `uv.lock` of
    its project records. Needs the program uv, and access to both indexes: the download step reads the
    wheels of each lock at each run, with a cache of its own.
    """
    del context
    directory = Path(output).resolve()
    listing = directory / IMAGE_ADAPTERS_FILE_NAME
    try:
        files = build_image_adapter_files(
            ADAPTER_PROJECTS_PATH,
            directory,
            listing,
            platform=platform,
            additional_indexes=(URLLIB3_FUTURE_ISOLATION_INDEX,),
        )
    except AdapterBuildError as error:
        raise SystemExit("\n".join(error.lines())) from None
    for file in files:
        print(f"{file.name} {file.version} sha256:{file.sha256}")
    print(f"Wrote {listing}: {len(files)} adapter files")


# ----- `adapters.publish-local`: the package index of the development stack (FR-083) -----------------

CA_FILE_NAME: Final = "infrahub-sync-development-ca.pem"
# The names of the certificate of the `package-index` service: on the network of the stack, and on
# the loopback address of the computer.
SERVICE_NAMES: Final = ("package-index", "localhost")
CA_VALIDITY: Final = datetime.timedelta(days=3650)
# Short enough for a client that limits the life of a certificate; a later run replaces an expired one.
SERVICE_VALIDITY: Final = datetime.timedelta(days=825)
_INDEX_PAGE: Final = """<!DOCTYPE html>
<html>
  <head>
    <meta name="pypi:repository-version" content="1.0">
    <title>{title}</title>
  </head>
  <body>
{links}
  </body>
</html>
"""


@dataclass(frozen=True)
class PackageIndexLayout:
    """The paths of `development/package-index/`, as the module docstring describes them."""

    root: Path

    @property
    def simple(self) -> Path:
        """The simple index: `index.html` and one folder for each package."""
        return self.root / "simple"

    @property
    def files(self) -> Path:
        """The wheels that the pages of the index link to."""
        return self.root / "files"

    @property
    def server_certificate(self) -> Path:
        """The certificate of the `package-index` service."""
        return self.root / "tls" / "server.pem"

    @property
    def server_key(self) -> Path:
        """The key of the certificate of the `package-index` service."""
        return self.root / "tls" / "server.key"

    @property
    def ca_key(self) -> Path:
        """The key of the development certificate authority; no service mounts it."""
        return self.root / "private" / "ca.key"

    @property
    def ca_certificates(self) -> Path:
        """The folder that holds the certificate authority alone, for INFRAHUB_SYNC_CA_CERTIFICATES."""
        return self.root / "ca-certificates"

    @property
    def ca_certificate(self) -> Path:
        """The certificate of the development certificate authority."""
        return self.ca_certificates / CA_FILE_NAME

    @property
    def ca_bundle(self) -> Path:
        """The bundle an author names in SSL_CERT_FILE: the public roots, then the development authority."""
        return self.root / "ca.pem"


@dataclass(frozen=True)
class SkippedProject:
    """An adapter project whose wheel is not in the index, and why."""

    name: str
    reason: str


@dataclass(frozen=True)
class PublishedIndex:
    """What one run of `publish_local_index` wrote."""

    wheels: tuple[Path, ...]
    skipped: tuple[SkippedProject, ...]
    certificates_created: tuple[str, ...] = field(default=())


def development_ca_directory(root: Path = PACKAGE_INDEX_PATH) -> Path | None:
    """The folder of the development certificate authority, when `publish-local` has written it."""
    layout = PackageIndexLayout(root)
    return layout.ca_certificates if layout.ca_certificate.is_file() else None


def _wheel_metadata(wheel: Path) -> Any:  # noqa: ANN401 -- an email.message.Message
    """Return the METADATA of a wheel as parsed headers."""
    with zipfile.ZipFile(wheel) as archive:
        name = next(
            (
                member
                for member in archive.namelist()
                if member.endswith(".dist-info/METADATA") and member.count("/") == 1
            ),
            None,
        )
        if name is None:
            msg = f"{wheel.name} holds no METADATA"
            raise ValueError(msg)
        return HeaderParser().parsestr(archive.read(name).decode("utf-8"))


def local_path_requirement(wheel: Path) -> str | None:
    """Return the first requirement of the wheel that names a file or a folder of this computer, or None.

    A wheel with one cannot be installed from the index on another computer, so it is not published.
    """
    for requirement in _wheel_metadata(wheel).get_all("Requires-Dist") or []:
        _, _, reference = requirement.partition("@")
        if reference.strip().lower().startswith("file:"):
            return requirement
    return None


def _uv_builder(context: Context) -> Callable[[Path, Path], str | None]:
    """Build a wheel with `uv build --wheel` and the fixed SOURCE_DATE_EPOCH; return why it failed, or None."""

    def build(project: Path, output: Path) -> str | None:
        result = context.run(
            f"uv build --wheel --quiet --out-dir {shlex.quote(str(output))} {shlex.quote(str(project))}",
            env={"SOURCE_DATE_EPOCH": SOURCE_DATE_EPOCH},
            hide="both",
            warn=True,
            pty=False,
        )
        if result is not None and result.ok:
            return None
        lines = [line for line in (result.stderr if result is not None else "").splitlines() if line.strip()]
        return f"`uv build --wheel` failed: {lines[-1].strip() if lines else 'no output'}"

    return build


def _write_if_changed(path: Path, content: bytes) -> None:
    """Write `content` to `path` unless the file already holds exactly those bytes."""
    if path.is_file() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _remove_others(directory: Path, keep: set[str]) -> None:
    """Remove every entry of `directory` whose name is not in `keep`."""
    if not directory.is_dir():
        return
    for entry in directory.iterdir():
        if entry.name in keep:
            continue
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def _index_page(title: str, links: Sequence[str]) -> bytes:
    return _INDEX_PAGE.format(title=html.escape(title), links="\n".join(links)).encode("utf-8")


def write_simple_index(layout: PackageIndexLayout, wheels: Sequence[Path]) -> tuple[Path, ...]:
    """Copy the wheels into `files/` and write the simple index (PEP 503) of exactly these wheels.

    Each link carries the SHA-256 of its file and the `Requires-Python` of the wheel. The pages are
    sorted by package and by file name, and a file that already holds the same bytes is not written
    again, so the same wheels give the same bytes. A wheel or a package of an earlier run that is
    not in `wheels` is removed. Returns the paths of the wheels in `files/`.
    """
    packages: dict[str, list[tuple[str, str, str | None]]] = {}
    copied: list[Path] = []
    for wheel in sorted(wheels, key=lambda path: path.name):
        content = wheel.read_bytes()
        target = layout.files / wheel.name
        _write_if_changed(target, content)
        copied.append(target)
        name = canonicalize_name(parse_wheel_filename(wheel.name)[0])
        requires_python = _wheel_metadata(wheel).get("Requires-Python")
        packages.setdefault(name, []).append((wheel.name, hashlib.sha256(content).hexdigest(), requires_python))
    _remove_others(layout.files, {path.name for path in copied})

    root_links = [f'    <a href="{html.escape(name)}/">{html.escape(name)}</a>' for name in sorted(packages)]
    _write_if_changed(layout.simple / "index.html", _index_page("Simple index", root_links))
    for name, files in sorted(packages.items()):
        links = []
        for file_name, sha256, requires_python in sorted(files):
            attribute = f' data-requires-python="{html.escape(requires_python)}"' if requires_python else ""
            href = html.escape(f"../../files/{file_name}#sha256={sha256}")
            links.append(f'    <a href="{href}"{attribute}>{html.escape(file_name)}</a>')
        _write_if_changed(layout.simple / name / "index.html", _index_page(f"Links for {name}", links))
    _remove_others(layout.simple, {"index.html", *packages})
    return tuple(copied)


def _write_private(path: Path, content: bytes) -> None:
    """Write a key readable by the owner only, in a folder that only the owner reads."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(content)


def _certificate_usable(path: Path, issuer: Any, now: datetime.datetime) -> bool:  # noqa: ANN401 -- a cryptography Certificate
    """Whether the certificate at `path` exists, is signed by `issuer`, and stays valid for a day."""
    from cryptography import x509  # noqa: PLC0415 -- lazy: the base install of the tasks has no `cryptography`
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415

    if not path.is_file():
        return False
    try:
        certificate = x509.load_pem_x509_certificate(path.read_bytes())
        certificate.verify_directly_issued_by(issuer)
    except (ValueError, TypeError, InvalidSignature):
        return False
    return certificate.not_valid_after_utc > now + datetime.timedelta(days=1)


def ensure_certificates(layout: PackageIndexLayout, *, now: datetime.datetime | None = None) -> tuple[str, ...]:
    """Create the development certificate authority and the certificate of the service when they are missing.

    The authority is created when its certificate or its key is missing; the certificate of the
    service when it is missing, expires within a day, or is not signed by the authority. The bundle
    `ca.pem` (the public roots of `certifi`, then the authority) and the copy in `ca-certificates/`
    are written again when they differ. Returns the names of what was created. No key is printed.
    """
    import certifi  # noqa: PLC0415 -- lazy, as `cryptography`
    from cryptography import x509  # noqa: PLC0415 -- lazy: the base install of the tasks has no `cryptography`
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: PLC0415

    now = now or datetime.datetime.now(datetime.timezone.utc)
    created: list[str] = []
    private = serialization.PrivateFormat.PKCS8
    no_password = serialization.NoEncryption()

    if layout.ca_key.is_file() and layout.ca_certificate.is_file():
        ca_key = serialization.load_pem_private_key(layout.ca_key.read_bytes(), password=None)
        ca_certificate = x509.load_pem_x509_certificate(layout.ca_certificate.read_bytes())
    else:
        ca_key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "infrahub-sync development stack"),
                x509.NameAttribute(NameOID.COMMON_NAME, "infrahub-sync development certificate authority"),
            ]
        )
        ca_certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + CA_VALIDITY)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=False,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        _write_private(layout.ca_key, ca_key.private_bytes(serialization.Encoding.PEM, private, no_password))
        layout.ca_certificates.mkdir(parents=True, exist_ok=True)
        layout.ca_certificate.write_bytes(ca_certificate.public_bytes(serialization.Encoding.PEM))
        created.append("development certificate authority")

    if not isinstance(ca_key, ec.EllipticCurvePrivateKey):
        msg = (
            f"{layout.ca_key} is not the key of the development certificate authority; remove the folder {layout.root}"
        )
        raise SystemExit(msg)

    if not (layout.server_key.is_file() and _certificate_usable(layout.server_certificate, ca_certificate, now)):
        server_key = ec.generate_private_key(ec.SECP256R1())
        server_certificate = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SERVICE_NAMES[0])]))
            .issuer_name(ca_certificate.subject)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + SERVICE_VALIDITY)
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        *(x509.DNSName(name) for name in SERVICE_NAMES),
                        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                    ]
                ),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(server_key.public_key()), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )
        # The `nginx` master process reads the key as root in the container, before it starts its workers.
        _write_private(layout.server_key, server_key.private_bytes(serialization.Encoding.PEM, private, no_password))
        layout.server_certificate.write_bytes(server_certificate.public_bytes(serialization.Encoding.PEM))
        created.append("certificate of the package-index service")

    authority = ca_certificate.public_bytes(serialization.Encoding.PEM)
    _write_if_changed(layout.ca_certificate, authority)
    public_roots = Path(certifi.where()).read_bytes()
    _write_if_changed(layout.ca_bundle, public_roots.rstrip(b"\n") + b"\n" + authority)
    return tuple(created)


def publish_local_index(
    projects: Sequence[Path],
    build: Callable[[Path, Path], str | None],
    *,
    root: Path = PACKAGE_INDEX_PATH,
    now: datetime.datetime | None = None,
) -> PublishedIndex:
    """Build the wheel of each project, write the simple index into `root`, and create the certificates.

    A project whose build fails, or whose wheel requires a file or a folder of this computer, is
    skipped and named with the reason; the others are published. Safe to run again: the same
    sources give the same bytes, and the certificates are created only when missing.
    """
    layout = PackageIndexLayout(root)
    wheels: list[Path] = []
    skipped: list[SkippedProject] = []
    with tempfile.TemporaryDirectory() as temporary:
        for project in projects:
            output = Path(temporary) / project.name
            output.mkdir()
            reason = build(project, output)
            built = sorted(output.glob("*.whl"))
            if reason is None and len(built) != 1:
                reason = f"the build wrote {len(built)} wheels instead of one"
            if reason is None and (requirement := local_path_requirement(built[0])) is not None:
                reason = f"the wheel requires a path of this computer: {requirement}"
            if reason is not None:
                skipped.append(SkippedProject(project.name, reason))
                continue
            wheels.extend(built)
        published = write_simple_index(layout, wheels)
    created = ensure_certificates(layout, now=now)
    return PublishedIndex(wheels=published, skipped=tuple(skipped), certificates_created=created)


@task(name="publish-local")
def publish_local(context: Context) -> None:
    """Build the adapter packages under adapters/ and write them, with a simple index, into development/package-index/.

    The `package-index` service of the development stack serves that folder at
    https://package-index/simple/ and at https://localhost:8443/simple/. Each wheel is built with
    `uv build --wheel` and a fixed SOURCE_DATE_EPOCH. Creates the development certificate authority
    and the certificate of the service when they are missing. Needs the program uv, and access to
    the package index for the build backend that the uv cache does not hold. Publishes nothing
    outside this computer. Safe to run again.
    """
    result = publish_local_index(adapter_projects(), _uv_builder(context))
    layout = PackageIndexLayout(PACKAGE_INDEX_PATH)
    where = layout.root.relative_to(REPO_BASE)
    for wheel in result.wheels:
        print(f"Published {wheel.name}")
    for project in result.skipped:
        print(f"Skipped {project.name}: {project.reason}")
    for created in result.certificates_created:
        print(f"Created the {created} in {where}")
    print(f"Wrote {where}/simple/: {len(result.wheels)} packages, {len(result.skipped)} skipped")
    shell_directory = os.environ.get(CA_CERTIFICATES_VARIABLE, "")
    if shell_directory and Path(shell_directory).resolve() != layout.ca_certificates.resolve():
        print(
            f"{CA_CERTIFICATES_VARIABLE} names {shell_directory}; copy {layout.ca_certificate.relative_to(REPO_BASE)} "
            "into it so that the Sync services trust the package index"
        )
    print(f"To lock a project against https://localhost:8443/simple/, set SSL_CERT_FILE={where}/ca.pem")
