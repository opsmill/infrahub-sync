"""A Git repository over HTTPS in a thread of a test: the smart protocol of ``git http-backend``.

The tests of the reader of an adapter source (spec 031, T162) and of the install from an adapter
source (T163) read a repository that a test made, through the same protocol as a Git host. The server
runs ``git http-backend`` for each request, as a CGI program, with the certificate of
:class:`tests.adapter_files.package_index.TestAuthority`. With ``token``, a request without the header
``Authorization: Basic`` of that token as its password is answered ``401``. ``redirect_to`` answers every
request with ``302`` to another server, to prove that the reader follows no redirect.
"""

from __future__ import annotations

import base64
import shutil
import ssl
import subprocess  # noqa: S404 -- argument lists only, no shell
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

    from typing_extensions import Self

    from tests.adapter_files.package_index import TestAuthority

GIT = shutil.which("git")
_IDENTITY = {
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
}


def _git(repository: Path, *arguments: str) -> str:
    assert GIT is not None
    finished = subprocess.run(  # noqa: S603 - a program of the test with fixed arguments
        [GIT, "-C", str(repository), *arguments],
        env={**_IDENTITY, "PATH": str(Path(GIT).parent)},
        capture_output=True,
        text=True,
        check=True,
    )
    return finished.stdout.strip()


@dataclass
class TestRepository:
    """A bare repository below ``root``, written through a work tree of the test."""

    __test__ = False

    root: Path
    name: str = "adapters.git"

    def __post_init__(self) -> None:
        """Make the bare repository and its work tree."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.bare = self.root / self.name
        self.work = self.root / "work"
        self.work.mkdir()
        _git(self.work, "init", "--quiet", "--initial-branch=main")
        _git(self.root, "init", "--quiet", "--bare", str(self.bare))
        # GitHub serves a commit that a fetch names by its identifier; so does this repository.
        _git(self.bare, "config", "uploadpack.allowAnySHA1InWant", "true")

    def commit(
        self, files: Mapping[str, bytes], *, links: Mapping[str, str] | None = None, message: str = "commit"
    ) -> str:
        """Replace the tree with ``files`` and the symbolic links ``links``, commit, push, and return the commit."""
        for path in self.work.iterdir():
            if path.name != ".git":
                shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
        for name, content in files.items():
            target = self.work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name, target_path in (links or {}).items():
            link = self.work / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target_path)
        _git(self.work, "add", "--all")
        _git(self.work, "commit", "--quiet", "--allow-empty", "-m", message)
        _git(self.work, "push", "--quiet", str(self.bare), "HEAD:refs/heads/main")
        return _git(self.work, "rev-parse", "HEAD")

    def branch(self, name: str) -> None:
        """Push the last commit as the branch ``name``."""
        _git(self.work, "push", "--quiet", str(self.bare), f"HEAD:refs/heads/{name}")

    def object_id(self, reference: str) -> str:
        """Return the object that ``reference`` names in the bare repository, unpeeled: a tag object for an annotated tag."""
        return _git(self.bare, "rev-parse", reference)

    def tag(self, name: str, *, annotated: bool = True) -> None:
        """Tag the last commit and push the tag."""
        arguments = ["tag", "-a", "-m", name, name] if annotated else ["tag", name]
        _git(self.work, *arguments)
        _git(self.work, "push", "--quiet", str(self.bare), f"refs/tags/{name}")


class GitServer:
    """Serves the bare repositories below ``root`` over HTTPS with ``git http-backend``."""

    def __init__(
        self,
        authority: TestAuthority,
        root: Path,
        *,
        token: str | None = None,
        redirect_to: str | None = None,
    ) -> None:
        assert GIT is not None
        self.authorizations: list[str | None] = []
        self.paths: list[str] = []
        self._token = token
        self._redirect_to = redirect_to
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(authority.certificate, authority.key)
        server = self
        git = GIT

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002, PLR6301 - the base class names it
                del format, args

            def do_GET(self) -> None:
                self._serve()

            def do_POST(self) -> None:
                self._serve()

            def _serve(self) -> None:
                server.paths.append(self.path)
                server.authorizations.append(self.headers.get("Authorization"))
                if server._redirect_to is not None:
                    self.send_response(302)
                    self.send_header("Location", server._redirect_to + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not server.authorized(self.headers.get("Authorization")):
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                parts = urlsplit(self.path)
                environment = {
                    "PATH": str(Path(git).parent),
                    "GIT_PROJECT_ROOT": str(root),
                    "GIT_HTTP_EXPORT_ALL": "1",
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "/dev/null",
                    "REQUEST_METHOD": self.command,
                    "PATH_INFO": parts.path,
                    "QUERY_STRING": parts.query,
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    "CONTENT_LENGTH": str(len(body)),
                    "REMOTE_ADDR": "127.0.0.1",
                }
                if self.headers.get("Content-Encoding"):
                    environment["HTTP_CONTENT_ENCODING"] = self.headers["Content-Encoding"]
                if self.headers.get("Git-Protocol"):
                    environment["GIT_PROTOCOL"] = self.headers["Git-Protocol"]
                finished = subprocess.run(  # noqa: S603 - the CGI program of Git, with fixed arguments
                    [git, "http-backend"], env=environment, input=body, capture_output=True, check=False
                )
                head, _, content = finished.stdout.partition(b"\r\n\r\n")
                status = 200
                headers: list[tuple[str, str]] = []
                for line in head.decode("latin-1").split("\r\n"):
                    name, _, value = line.partition(":")
                    if name.lower() == "status":
                        status = int(value.strip().split()[0])
                    elif name:
                        headers.append((name, value.strip()))
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.socket = context.wrap_socket(self._httpd.socket, server_side=True)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def authorized(self, header: str | None) -> bool:
        """Whether a request with this ``Authorization`` header is answered."""
        if self._token is None:
            return True
        if header is None or not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header.removeprefix("Basic ")).decode()
        except ValueError:
            return False
        return decoded.partition(":")[2] == self._token

    def address(self, name: str = "adapters.git") -> str:
        """The address of a repository of the server."""
        return f"https://127.0.0.1:{self._httpd.server_address[1]}/{name}"

    def __enter__(self) -> Self:
        """Start serving."""
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        """Stop serving."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
