"""The network of an install: the address rules of a package index, and the proxy variables (spec 031, FR-068, FR-073a).

The deployment sets the network in the environment of the Sync API and of each sync worker. The build
worker and the build code of adapter files are removed (T247, T248):

- an address of a package index is HTTPS, with a host, and holds no user, no password, no query
  and no fragment (:func:`index_address_refusal`); two addresses are the same index when
  :func:`index_address_key` gives the same text;
- the proxy is the standard variables ``HTTPS_PROXY``, ``HTTP_PROXY`` and ``NO_PROXY`` and their
  lower-case forms. :func:`proxy_environment` copies each one that an environment sets, with the
  same name and value, and no other proxy variable (``ALL_PROXY`` is not passed). The values are
  not checked and not changed.

A proxy address can hold a user name and a password, so :func:`proxy_secret_values` returns the
values that the output of ``uv`` and ``git``, the records and the log lines lose: the whole address
of each proxy variable and its password, as written and decoded. ``NO_PROXY`` holds host names and no
credential: it is copied, and not redacted, so that a host name in a record stays intact.

This module is part of the base install: it imports nothing of the service profile.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from urllib.parse import unquote, urlsplit, urlunsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "PROXY_ADDRESS_VARIABLES",
    "PROXY_VARIABLES",
    "PUBLIC_PACKAGE_INDEX",
    "index_address_key",
    "index_address_refusal",
    "proxy_environment",
    "proxy_secret_values",
]

PUBLIC_PACKAGE_INDEX: Final = "https://pypi.org/simple/"
"""The main index of a caller that names none: the public Python Package Index (FR-068)."""
PROXY_ADDRESS_VARIABLES: Final = ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")
"""The proxy variables that hold an address, which can hold a user name and a password."""
PROXY_VARIABLES: Final = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
"""The proxy variables that the environment of ``uv`` and of ``git`` takes from its caller (FR-073a)."""


def index_address_refusal(address: str) -> str | None:
    """Return the rule that the address of a package index breaks, or ``None`` when it keeps every rule.

    The text names the rule and never quotes the address.
    """
    try:
        parts = urlsplit(address)
        _ = parts.port
    except ValueError:
        return "is not an address that can be read"
    if not address or not address.isprintable() or any(character.isspace() for character in address):
        return "is not an address that can be read"
    if parts.scheme.lower() != "https" or not parts.hostname:
        return "must be an https:// address with a host"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return "must hold no user name and no password"
    if parts.query or parts.fragment or "?" in address or "#" in address:
        return "must hold no query and no fragment"
    return None


def index_address_key(address: str) -> str:
    """Return the address in a form that compares equal for ``.../simple`` and ``.../simple/`` and any letter case of the host."""
    parts = urlsplit(address.strip())
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def proxy_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """Return each proxy variable of :data:`PROXY_VARIABLES` that ``environ`` sets, with its value unchanged.

    A variable set to an empty value is copied too: ``uv`` and ``git`` read it as their caller would.
    """
    return {name: environ[name] for name in PROXY_VARIABLES if name in environ}


def proxy_secret_values(proxy: Mapping[str, str]) -> tuple[str, ...]:
    """Return the values of the proxy that no output, record or log line holds, longest first.

    For each variable of :data:`PROXY_ADDRESS_VARIABLES`: the whole value, and, when the address
    holds a password, its user name and password part and the password, as written and decoded.
    A user name alone is not returned: it is not a secret by itself, and a short one would hide
    words of every line.
    """
    values: set[str] = set()
    for name in PROXY_ADDRESS_VARIABLES:
        value = proxy.get(name)
        if not value:
            continue
        values.add(value)
        netloc = urlsplit(value if "://" in value else f"http://{value}").netloc
        userinfo, _at, _host = netloc.rpartition("@")
        _user, colon, password = userinfo.partition(":")
        if colon and password:
            values.update((userinfo, password, unquote(password)))
    return tuple(sorted((value for value in values if value), key=lambda value: (len(value), value), reverse=True))
