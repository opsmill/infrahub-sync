"""A local HTTP proxy that accepts ``CONNECT`` and records each host it reaches, in a thread of a test.

The proxy opens a tunnel to the host and port of each ``CONNECT`` request and copies the bytes both
ways. It never sees inside the TLS of the tunnel. ``hosts`` records each ``host:port`` that a client
asked for, and ``proxy_authorizations`` the ``Proxy-Authorization`` header of each request.
"""

from __future__ import annotations

import select
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing_extensions import Self

_BUFFER = 65536


class ConnectProxy:
    """An HTTP proxy on ``127.0.0.1`` that tunnels ``CONNECT`` requests and answers any other method ``405``."""

    def __init__(self) -> None:
        self.hosts: list[str] = []
        self.proxy_authorizations: list[str | None] = []
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002, PLR6301 - the base class names it
                del format, args

            def do_CONNECT(self) -> None:
                proxy.hosts.append(self.path)
                proxy.proxy_authorizations.append(self.headers.get("Proxy-Authorization"))
                host, _, port = self.path.rpartition(":")
                try:
                    upstream = socket.create_connection((host, int(port)), timeout=10)
                except (OSError, ValueError):
                    self.send_error(502)
                    return
                self.send_response(200, "Connection established")
                self.end_headers()
                _tunnel(self.connection, upstream)

            def do_GET(self) -> None:
                proxy.hosts.append(self.path)
                self.send_error(405)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def address(self) -> str:
        """The address of the proxy, as a client names it in ``HTTPS_PROXY``."""
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def address_with(self, user: str, password: str) -> str:
        """The address of the proxy with a user name and a password."""
        return f"http://{user}:{password}@127.0.0.1:{self._httpd.server_address[1]}"

    def __enter__(self) -> Self:
        """Start serving."""
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        """Stop serving."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


def _tunnel(client: socket.socket, upstream: socket.socket) -> None:
    """Copy the bytes between the two sockets until one closes."""
    sockets = [client, upstream]
    try:
        while True:
            readable, _, broken = select.select(sockets, [], sockets, 30)
            if broken or not readable:
                return
            for source in readable:
                data = source.recv(_BUFFER)
                if not data:
                    return
                (upstream if source is client else client).sendall(data)
    except OSError:
        return
    finally:
        upstream.close()
