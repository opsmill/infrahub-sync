"""The destination facts of an installed declaration (spec 036, FR-001, FR-002, T003).

``dev/specs/036-write-non-infrahub-destinations/contracts/declaration.md`` states the fields, their
defaults and the install refusals. The declaration of an adapter file may state the roles
``["source"]``, ``["destination"]`` or ``["source", "destination"]``, the write operations it
supports, and whether it reads the destination schema. The packaged Infrahub declaration keeps its
own rule.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from infrahub_sync.adapter_files.declaration import (
    DECLARATION_FILE_NAME,
    AdapterDeclarationError,
    PackagedDeclaration,
    parse_declaration,
    parse_packaged_declaration,
)
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.service.adapter_checks import AdapterFileRefusedError, check_sync_adapter_name

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures"
INFRAHUB_DECLARATION = REPO_ROOT / "infrahub_sync" / "adapters" / "infrahub.adapter.json"
PEERINGMANAGER_DESTINATION = FIXTURES / "declarations" / "peeringmanager-destination.json"
_DESTINATION_FIELDS = frozenset({"destination_write_operations", "destination_schema_read"})

_SOURCE: dict[str, Any] = {
    "format_version": 1,
    "name": "peeringmanager",
    "version": "2.0.0",
    "sync_versions": ">=3.0.0a1,<4",
    "python_tag": PURE_PYTHON_TAG,
    "platform": PURE_PLATFORM,
    "roles": ["source"],
    "allowed_settings": ["url", "token"],
    "credential_setting_paths": ["token"],
    "credential_fields": {"fixed": {"token": "token"}, "by_setting": None},
    "incremental_extraction": False,
    "rules": [],
    "entry": {
        "adapter": "infrahub_sync_peeringmanager.adapter:PeeringmanagerAdapter",
        "model": "infrahub_sync_peeringmanager.adapter:PeeringmanagerModel",
    },
    "request_error_modules": [],
}


def _document(**changes: object) -> bytes:
    """Return the source declaration with top-level fields replaced."""
    data = copy.deepcopy(_SOURCE)
    data.update(changes)
    return json.dumps(data).encode()


def _refusal(document: bytes) -> AdapterDeclarationError:
    with pytest.raises(AdapterDeclarationError) as refused:
        parse_declaration(document)
    return refused.value


# --- Accepted declarations -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "roles"),
    [
        pytest.param({}, ("source",), id="source"),
        pytest.param({"roles": ["destination"], "destination_schema_read": True}, ("destination",), id="destination"),
        pytest.param(
            {"roles": ["source", "destination"], "destination_schema_read": True},
            ("source", "destination"),
            id="source-and-destination",
        ),
    ],
)
def test_each_accepted_role_list_parses(changes: dict[str, Any], roles: tuple[str, ...]) -> None:
    assert parse_declaration(_document(**changes)).roles == roles


def test_the_destination_fields_default_to_no_writes_and_no_schema_read() -> None:
    declaration = parse_declaration(_document())

    assert declaration.destination_write_operations == ()
    assert declaration.destination_schema_read is False


def test_a_destination_states_its_write_operations_and_its_schema_read() -> None:
    declaration = parse_declaration(
        _document(
            roles=["source", "destination"],
            destination_schema_read=True,
            destination_write_operations=["create", "update", "delete"],
        )
    )

    assert declaration.destination_write_operations == ("create", "update", "delete")
    assert declaration.destination_schema_read is True


def test_the_test_destination_declaration_parses_as_an_installed_declaration() -> None:
    declaration = parse_declaration(_as_adapter_file(PEERINGMANAGER_DESTINATION))

    assert declaration.name == "peeringmanager"
    assert declaration.roles == ("source", "destination")
    assert declaration.destination_write_operations == ("create", "update")
    assert declaration.destination_schema_read is True


# --- Install refusals ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "field", "rule"),
    [
        pytest.param(
            {"roles": ["destination"]},
            "destination_schema_read",
            "must be true for an adapter with the role destination",
            id="destination-without-the-schema-read",
        ),
        pytest.param(
            {"roles": ["source", "destination"], "destination_schema_read": False},
            "destination_schema_read",
            "must be true for an adapter with the role destination",
            id="destination-with-the-schema-read-false",
        ),
        pytest.param(
            {"destination_schema_read": True},
            "destination_schema_read",
            "can be true only with the role destination",
            id="schema-read-without-the-destination-role",
        ),
        pytest.param(
            {"destination_write_operations": ["create"]},
            "destination_write_operations",
            "can be stated only with the role destination",
            id="writes-without-the-destination-role",
        ),
        pytest.param(
            {
                "roles": ["source", "destination"],
                "destination_schema_read": True,
                "destination_write_operations": ["create", "create"],
            },
            "destination_write_operations",
            "an item is listed twice",
            id="duplicate-write-operation",
        ),
        pytest.param(
            {
                "roles": ["source", "destination"],
                "destination_schema_read": True,
                "destination_write_operations": ["drop"],
            },
            "destination_write_operations.0",
            None,
            id="unknown-write-operation",
        ),
        pytest.param(
            {"roles": ["destination", "source"], "destination_schema_read": True},
            "roles",
            None,
            id="roles-in-another-order",
        ),
        pytest.param(
            {"roles": ["destination", "destination"], "destination_schema_read": True},
            "roles",
            None,
            id="destination-twice",
        ),
        pytest.param({"destination_schema_read": "yes"}, "destination_schema_read", None, id="schema-read-not-a-bool"),
    ],
)
def test_a_declaration_that_breaks_a_destination_rule_is_refused(
    changes: dict[str, Any], field: str, rule: str | None
) -> None:
    refused = _refusal(_document(**changes))

    assert (refused.code, refused.field) == ("adapter-declaration-invalid", field)
    if rule is not None:
        assert str(refused) == f"declaration field {field!r} is invalid: {rule}"


def test_an_install_named_infrahub_is_still_refused_as_reserved() -> None:
    declaration = parse_declaration(
        _document(name="infrahub", roles=["source", "destination"], destination_schema_read=True)
    )

    with pytest.raises(AdapterFileRefusedError) as refused:
        check_sync_adapter_name(declaration.name, declaration.version)

    assert (refused.value.code, refused.value.details) == ("adapter-name-reserved", {"name": "infrahub"})


# --- Declarations that parse today -----------------------------------------------------------------


def test_the_packaged_infrahub_declaration_still_parses() -> None:
    declaration = parse_packaged_declaration(INFRAHUB_DECLARATION.read_bytes())

    assert declaration.roles == ("source", "destination")
    assert declaration.destination_write_operations == ("create", "update")
    assert declaration.destination_schema_read is False


def test_a_packaged_declaration_that_states_the_schema_read_is_refused() -> None:
    document = json.loads(INFRAHUB_DECLARATION.read_bytes())
    document["destination_schema_read"] = True

    with pytest.raises(AdapterDeclarationError) as refused:
        parse_packaged_declaration(json.dumps(document).encode())

    assert (refused.value.code, refused.value.field) == ("adapter-declaration-invalid", "destination_schema_read")


def _as_adapter_file(path: Path) -> bytes:
    """Return the document at ``path`` with the tags that registration adds when the copy has none."""
    document = json.loads(path.read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return json.dumps(document).encode()


_SOURCE_DECLARATIONS = sorted(
    path
    for path in FIXTURES.rglob("*.json")
    if path.name == DECLARATION_FILE_NAME or path.name.endswith(".adapter.json")
)


@pytest.mark.parametrize("path", _SOURCE_DECLARATIONS, ids=lambda path: str(path.relative_to(FIXTURES)))
def test_each_fixture_declaration_parses_to_the_same_facts(path: Path) -> None:
    packaged = path.name.endswith(".adapter.json")
    document = path.read_bytes() if packaged else _as_adapter_file(path)
    declaration = parse_packaged_declaration(document) if packaged else parse_declaration(document)
    stated = json.loads(document)

    dumped = declaration.model_dump(mode="json")

    assert {field: dumped[field] for field in stated} == stated
    assert set(dumped) - set(stated) <= {*_DESTINATION_FIELDS, "entry"}
    assert dumped["destination_write_operations"] == []
    assert dumped["destination_schema_read"] is False
    assert isinstance(declaration, PackagedDeclaration) is packaged


def test_the_fixtures_hold_the_declarations_of_the_maintained_adapters() -> None:
    assert len(_SOURCE_DECLARATIONS) >= 10
