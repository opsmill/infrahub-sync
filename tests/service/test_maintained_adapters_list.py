"""The list of maintained adapters in the Sync package and its reader (spec 031, T272; FR-032a).

The list is ``infrahub_sync/maintained_adapters.json`` (decision of T265). Each entry gives the
``name``, the ``repository`` address, the ``directory`` of the adapter in that repository, the
``tag`` (``<name>/v<version>``, FR-047) and the full ``commit`` SHA. The reader is tested with lists
of the test; ``tests/test_maintained_adapters_release_check.py`` checks the shipped list.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.service.maintained_adapters import (
    MAINTAINED_ADAPTERS_FILE_NAME,
    MaintainedAdapter,
    MaintainedAdaptersListError,
    normalized_address,
    packaged_maintained_adapters,
    parse_maintained_adapters,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

COMMIT = "0123456789abcdef0123456789abcdef01234567"
ENTRY: dict[str, str] = {
    "name": "netbox",
    "repository": "https://github.com/opsmill/infrahub-sync-adapters",
    "directory": "adapters/netbox",
    "tag": "netbox/v1.2.0",
    "commit": COMMIT,
}


def _document(*entries: Mapping[str, Any]) -> bytes:
    return json.dumps({"adapters": list(entries)}).encode()


def test_the_list_of_the_package_is_read() -> None:
    """The file of the package has the shape of the contract and names at least one adapter."""
    assert MAINTAINED_ADAPTERS_FILE_NAME == "maintained_adapters.json"
    assert packaged_maintained_adapters()


def test_an_entry_is_read_with_its_five_fields() -> None:
    (adapter,) = parse_maintained_adapters(_document(ENTRY))

    assert adapter == MaintainedAdapter(
        name="netbox",
        repository="https://github.com/opsmill/infrahub-sync-adapters",
        directory="adapters/netbox",
        tag="netbox/v1.2.0",
        commit=COMMIT,
    )
    assert adapter.version == "1.2.0"


def test_the_listed_version_is_the_normalized_version_of_the_tag() -> None:
    """The listed version compares with the normalized version that an install records."""
    (adapter,) = parse_maintained_adapters(_document({**ENTRY, "tag": "netbox/v1.2.0-rc1"}))

    assert adapter.tag == "netbox/v1.2.0-rc1"
    assert adapter.version == "1.2.0rc1"


@pytest.mark.parametrize(
    "change",
    [
        {"name": "NetBox"},
        {"repository": "http://github.com/opsmill/infrahub-sync-adapters"},
        {"repository": "https://user@github.com/opsmill/infrahub-sync-adapters"},
        {"directory": "../netbox"},
        {"directory": "/adapters/netbox"},
        {"tag": "v1.2.0"},
        {"tag": "nautobot/v1.2.0"},
        {"tag": "netbox/v"},
        {"tag": "netbox/vnext"},
        {"commit": "0123456"},
        {"commit": COMMIT.upper()},
        {"other": "field"},
    ],
    ids=[
        "name",
        "http",
        "user",
        "parent-directory",
        "absolute-directory",
        "tag-without-name",
        "tag-of-another-name",
        "tag-without-version",
        "tag-with-unparsable-version",
        "short-commit",
        "upper-case-commit",
        "other-field",
    ],
)
def test_an_entry_outside_the_rules_is_refused(change: dict[str, str]) -> None:
    with pytest.raises(MaintainedAdaptersListError):
        parse_maintained_adapters(_document({**ENTRY, **change}))


@pytest.mark.parametrize("field", sorted(ENTRY))
def test_an_entry_without_a_field_is_refused(field: str) -> None:
    entry = {key: value for key, value in ENTRY.items() if key != field}

    with pytest.raises(MaintainedAdaptersListError):
        parse_maintained_adapters(_document(entry))


@pytest.mark.parametrize(
    "document",
    [b"not json", b"[]", b'{"adapters": {}}', b'{"adapters": [], "other": 1}', b'{"adapters": ["netbox"]}'],
    ids=["not-json", "array", "object-of-adapters", "other-key", "text-entry"],
)
def test_a_document_of_another_shape_is_refused(document: bytes) -> None:
    with pytest.raises(MaintainedAdaptersListError):
        parse_maintained_adapters(document)


def test_a_name_listed_twice_is_refused() -> None:
    with pytest.raises(MaintainedAdaptersListError, match="netbox"):
        parse_maintained_adapters(_document(ENTRY, ENTRY))


@pytest.mark.parametrize(
    "address",
    [
        "https://github.com/opsmill/infrahub-sync-adapters",
        "HTTPS://GitHub.com/opsmill/infrahub-sync-adapters",
        "https://github.com/opsmill/infrahub-sync-adapters/",
        "https://github.com/opsmill/infrahub-sync-adapters.git",
        "https://github.com/opsmill/infrahub-sync-adapters.git/",
    ],
)
def test_the_spellings_of_one_repository_have_one_normalized_address(address: str) -> None:
    assert normalized_address(address) == "https://github.com/opsmill/infrahub-sync-adapters"


def test_the_path_keeps_its_letter_case_in_the_normalized_address() -> None:
    assert normalized_address("https://github.com/OpsMill/Adapters") != normalized_address(
        "https://github.com/opsmill/adapters"
    )
