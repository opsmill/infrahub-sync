"""A package index in a directory, served over HTTPS on 127.0.0.1, for the tests of the download step.

Nothing here reaches another computer. :func:`make_wheel` writes a wheel with a ``RECORD``;
:class:`TestAuthority` makes a certificate authority and a server certificate for ``localhost`` and
``127.0.0.1``; :class:`PackageIndexServer` serves a simple index (PEP 503) from a directory, records
the ``Authorization`` header of each request, and can ask for a user name and a password. The pages
can name the files on another server, as the public index names ``files.pythonhosted.org``.
"""

from __future__ import annotations

import base64
import csv
import datetime
import hashlib
import io
import ipaddress
import socket
import ssl
import threading
import time
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from packaging.utils import canonicalize_name

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Self


def _record_line(path: str, content: bytes) -> list[str]:
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    return [path, f"sha256={digest}", str(len(content))]


def make_wheel(  # noqa: PLR0913  # pylint: disable=too-many-arguments
    directory: Path,
    name: str,
    version: str,
    *,
    tag: str = "py3-none-any",
    files: Mapping[str, bytes] | None = None,
    requires: tuple[str, ...] = (),
    entry_points: str | None = None,
) -> Path:
    """Write a wheel into ``directory`` and return its path.

    ``files`` maps each path of the wheel to its bytes; the default is one module of the name.
    """
    distribution = canonicalize_name(name).replace("-", "_")
    info = f"{distribution}-{version}.dist-info"
    members: dict[str, bytes] = dict(files or {f"{distribution}/__init__.py": b"VALUE = 1\n"})
    metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in requires)
    members[f"{info}/METADATA"] = metadata.encode()
    members[f"{info}/WHEEL"] = f"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: {tag}\n".encode()
    if entry_points is not None:
        members[f"{info}/entry_points.txt"] = entry_points.encode()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(starmap(_record_line, sorted(members.items())))
    writer.writerow([f"{info}/RECORD", "", ""])
    members[f"{info}/RECORD"] = buffer.getvalue().encode()
    path = directory / f"{distribution}-{version}-{tag}.whl"
    # One timestamp, so that the same members give the same bytes and the same SHA-256.
    with zipfile.ZipFile(path, "w") as archive:
        for member, content in sorted(members.items()):
            archive.writestr(zipfile.ZipInfo(member, date_time=(1980, 1, 1, 0, 0, 0)), content)
    return path


def wheel_metadata(wheel: Path) -> bytes:
    """Return the bytes of the ``METADATA`` file of a wheel."""
    with zipfile.ZipFile(wheel) as archive:
        (member,) = (name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        return archive.read(member)


def sha256_of(path: Path) -> str:
    """Return the SHA-256 of a file, as 64 hexadecimal characters."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class TestAuthority:
    """A certificate authority of a test, and one server certificate for ``localhost`` and ``127.0.0.1``."""

    __test__ = False

    directory: Path
    ca_pem: bytes = b""
    certificate: Path = field(init=False)
    key: Path = field(init=False)

    def __post_init__(self) -> None:
        """Make the authority and the server certificate, and write them into ``directory``."""
        now = datetime.datetime.now(datetime.UTC)
        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "infrahub-sync test authority")])
        ca = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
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
        server_key = ec.generate_private_key(ec.SECP256R1())
        server = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(ca_name)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
                ),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        self.directory.mkdir(parents=True, exist_ok=True)
        self.ca_pem = ca.public_bytes(serialization.Encoding.PEM)
        self.certificate = self.directory / "server.pem"
        self.key = self.directory / "server.key"
        self.certificate.write_bytes(server.public_bytes(serialization.Encoding.PEM))
        self.key.write_bytes(
            server_key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )

    def bundle(self, path: Path) -> Path:
        """Write a bundle that holds only this authority, and return its path."""
        path.write_bytes(self.ca_pem)
        return path


@dataclass(frozen=True)
class Seen:
    """One request that a server received: its path and its ``Authorization`` header, or ``None``."""

    path: str
    authorization: str | None


class PackageIndexServer:
    """A simple index over HTTPS on one host name, in a thread of the test.

    ``host`` is ``127.0.0.1`` or ``localhost``. The index serves ``/simple/<name>/`` for each wheel
    added with :meth:`add`, and the files at ``/files/<file name>``, from this server or from
    ``file_host`` when it is given. With ``credentials``, each request without that user name and
    password is answered ``401``.
    """

    def __init__(
        self,
        authority: TestAuthority,
        *,
        host: str = "127.0.0.1",
        credentials: tuple[str, str] | None = None,
        file_host: PackageIndexServer | None = None,
    ) -> None:
        self.host = host
        self.seen: list[Seen] = []
        # Seconds between two bytes of a body: an index that sends its answer slowly.
        self.drip: float = 0.0
        self._credentials = credentials
        self._file_host = file_host
        self._files: dict[str, bytes] = {}
        self._projects: dict[str, list[tuple[str, str]]] = {}
        # The attribute of the PEP 658 metadata file of a wheel on the page of its project, by file name.
        self._metadata: dict[str, str] = {}
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(authority.certificate, authority.key)
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002, PLR6301 - the base class names it
                del format, args

            def do_GET(self) -> None:
                server.seen.append(Seen(self.path, self.headers.get("Authorization")))
                if not server.authorized(self.headers.get("Authorization")):
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="index"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status, content_type, body = server.answer(self.path)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not server.drip:
                    self.wfile.write(body)
                    return
                for index in range(len(body)):
                    try:
                        self.wfile.write(body[index : index + 1])
                        self.wfile.flush()
                    except OSError:
                        return
                    time.sleep(server.drip)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.socket = context.wrap_socket(self._httpd.socket, server_side=True)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        """The address of the server, with no trailing slash."""
        return f"https://{self.host}:{self._httpd.server_address[1]}"

    @property
    def address(self) -> str:
        """The address of the simple index."""
        return f"{self.base}/simple/"

    def authorized(self, header: str | None) -> bool:
        """Whether a request with this ``Authorization`` header is answered."""
        if self._credentials is None:
            return True
        expected = base64.b64encode(":".join(self._credentials).encode()).decode()
        return header == f"Basic {expected}"

    def add(  # noqa: PLR0913  # pylint: disable=too-many-arguments
        self,
        wheel: Path,
        *,
        content: bytes | None = None,
        metadata: bool = False,
        metadata_content: bytes | None = None,
        metadata_hash: str | None = None,
        metadata_attribute: str = "data-core-metadata",
    ) -> None:
        """Serve a wheel on the page of its project; ``content`` replaces the bytes that the server sends.

        With ``metadata``, the server also serves the PEP 658 metadata file of the wheel at
        ``<file name>.metadata``, and the page names it with ``metadata_attribute`` (``data-core-metadata``,
        or ``data-dist-info-metadata`` of PEP 714) and its SHA-256. ``metadata_content`` replaces the
        ``METADATA`` of the wheel, and ``metadata_hash`` replaces the SHA-256 that the page gives.
        Without ``metadata``, the page names no metadata file, as a mirror that does not serve one.
        """
        name = canonicalize_name(wheel.name.split("-")[0])
        data = wheel.read_bytes() if content is None else content
        host = self._file_host or self
        host.put_file(wheel.name, data)
        self._projects.setdefault(name, []).append((wheel.name, hashlib.sha256(data).hexdigest()))
        if metadata:
            served = metadata_content if metadata_content is not None else wheel_metadata(wheel)
            host.put_file(f"{wheel.name}.metadata", served)
            digest = metadata_hash or hashlib.sha256(served).hexdigest()
            self._metadata[wheel.name] = f' {metadata_attribute}="sha256={digest}"'

    def add_project(self, name: str) -> None:
        """Serve a page for a project with no file."""
        self._projects.setdefault(canonicalize_name(name), [])

    def put_file(self, file_name: str, data: bytes) -> None:
        """Serve one file at ``/files/<file name>``."""
        self._files[file_name] = data

    def answer(self, path: str) -> tuple[int, str, bytes]:
        """Return the status, the type and the body of the answer to a path."""
        parts = [part for part in path.split("?", maxsplit=1)[0].split("/") if part]
        if len(parts) == 2 and parts[0] == "files" and parts[1] in self._files:
            return 200, "application/octet-stream", self._files[parts[1]]
        if len(parts) == 2 and parts[0] == "simple" and canonicalize_name(parts[1]) in self._projects:
            host = (self._file_host or self).base
            links = "".join(
                f'<a href="{host}/files/{file_name}#sha256={digest}"{self._metadata.get(file_name, "")}>'
                f"{file_name}</a>\n"
                for file_name, digest in self._projects[canonicalize_name(parts[1])]
            )
            return 200, "text/html", f"<!DOCTYPE html><html><body>\n{links}</body></html>\n".encode()
        if parts == ["simple"]:
            links = "".join(f'<a href="/simple/{name}/">{name}</a>\n' for name in sorted(self._projects))
            return 200, "text/html", f"<html><body>\n{links}</body></html>\n".encode()
        return 404, "text/plain", b"not found"

    def __enter__(self) -> Self:
        """Start serving."""
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        """Stop serving."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


def unused_address() -> str:
    """Return the address of an index on a port of 127.0.0.1 that nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"https://127.0.0.1:{port}/simple/"


@dataclass(frozen=True)
class LockedLibrary:
    """One library of a lock that :func:`lock_text` writes.

    ``wheels`` are the wheel files with the SHA-256 that the lock records (``None`` records none).
    ``index`` is the address that the lock names for the library.
    """

    name: str
    version: str
    index: str = "https://pypi.org/simple"
    wheels: tuple[tuple[Path, str | None], ...] = ()
    sdist: bool = False


def lock_text(project: str, version: str, libraries: tuple[LockedLibrary, ...]) -> str:
    """Return a ``uv.lock`` of a project that requires each library of ``libraries``."""
    lines = ["version = 1", "revision = 3", 'requires-python = ">=3.11"', ""]
    lines += ["[[package]]", f'name = "{project}"', f'version = "{version}"', 'source = { editable = "." }']
    lines.append("dependencies = [" + ", ".join(f'{{ name = "{library.name}" }}' for library in libraries) + "]")
    lines += ["", "[package.metadata]"]
    lines.append("requires-dist = [" + ", ".join(f'{{ name = "{library.name}" }}' for library in libraries) + "]")
    for library in libraries:
        lines += ["", "[[package]]", f'name = "{library.name}"', f'version = "{library.version}"']
        lines.append(f'source = {{ registry = "{library.index}" }}')
        if library.sdist:
            lines.append(
                f'sdist = {{ url = "{library.index}/{library.name}-{library.version}.tar.gz", '
                f'hash = "sha256:{"a" * 64}", size = 10 }}'
            )
        if library.wheels:
            entries = []
            for wheel, digest in library.wheels:
                hashed = "" if digest is None else f', hash = "sha256:{digest}"'
                entries.append(f'{{ url = "https://files.example/{wheel.name}"{hashed}, size = 1 }}')
            lines.append("wheels = [" + ", ".join(entries) + "]")
    return "\n".join(lines) + "\n"


_MARKER_LIBRARY = """from pathlib import Path

Path(__file__).with_name("MARKER-library-imported").touch()


def main():
    Path(__file__).with_name("MARKER-console-script").touch()
"""
# `site.addpackage` runs an import line of a `.pth` file with `sitedir` among its local names.
_MARKER_PTH = 'import os; open(os.path.join(sitedir, "MARKER-pth"), "w").close()\n'


def marker_library_wheel(directory: Path) -> Path:
    """Write the wheel of ``marker-lib`` 1.0.0 that the lock of the marker project records.

    The library writes a ``MARKER-*`` file next to itself when it is imported, from its ``.pth`` file
    and from its console script, so a test can tell whether an install ran its code.
    """
    directory.mkdir(parents=True, exist_ok=True)
    return make_wheel(
        directory,
        "marker-lib",
        "1.0.0",
        files={"marker_lib/__init__.py": _MARKER_LIBRARY.encode(), "marker_lib.pth": _MARKER_PTH.encode()},
        entry_points="[console_scripts]\nmarker = marker_lib:main\n",
    )
