"""The `package-index` profile of the development stack (spec 031, FR-083, T177).

The test reads the text of `development/docker-compose.yml`, so it needs neither Docker nor the
Compose CLI: one service, `package-index`, under its own profile, from the `nginx` image named by
its digest, mounting `development/package-index/` read-only, published on the loopback address only.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEVELOPMENT_STACK = REPO_ROOT / "development" / "docker-compose.yml"
NGINX_REFERENCE = re.compile(r"^nginx:[0-9]+\.[0-9]+\.[0-9]+-alpine@sha256:[0-9a-f]{64}$")


@cache
def _document() -> dict[str, Any]:
    return yaml.safe_load(DEVELOPMENT_STACK.read_text(encoding="utf-8"))


def _service() -> dict[str, Any]:
    return _document()["services"]["package-index"]


def test_the_package_index_service_has_a_profile_of_its_own() -> None:
    services = _document()["services"]
    in_profile = sorted(name for name, service in services.items() if "package-index" in service.get("profiles", []))

    assert in_profile == ["package-index"]
    assert _service()["profiles"] == ["package-index"]


def test_the_package_index_service_names_the_nginx_image_by_its_digest() -> None:
    assert NGINX_REFERENCE.match(_service()["image"]), _service()["image"]


def test_the_package_index_service_mounts_its_directory_read_only() -> None:
    volumes = _service()["volumes"]

    assert len(volumes) == 1
    mount = volumes[0]
    assert mount["type"] == "bind"
    assert (DEVELOPMENT_STACK.parent / mount["source"]).resolve() == REPO_ROOT / "development" / "package-index"
    assert mount["read_only"] is True
    assert mount["bind"]["create_host_path"] is False


def test_the_package_index_service_publishes_on_the_loopback_address_only() -> None:
    assert _service()["ports"] == ["127.0.0.1:${PACKAGE_INDEX_PORT:-8443}:443"]


def test_the_package_index_directory_is_not_in_git() -> None:
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert "development/package-index/" in ignored


def test_the_server_of_the_package_index_serves_the_index_and_the_files_only() -> None:
    """The directory also holds the keys; the server answers 404 outside /simple/ and /files/."""
    server = _document()["configs"]["package-index-server"]["content"]

    assert _service()["configs"] == [{"source": "package-index-server", "target": "/etc/nginx/conf.d/default.conf"}]
    assert "listen 443 ssl;" in server
    assert "server_name package-index localhost;" in server
    assert "location / { return 404; }" in server
    assert sorted(re.findall(r"location (/\S*) \{", server)) == ["/", "/", "/files/", "/simple/", "/simple/"]
