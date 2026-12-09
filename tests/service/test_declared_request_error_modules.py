"""The request error modules that the failure cause reads come from the declarations (spec 031).

Until spec 031, ``failure_cause`` held the table ``("pynetbox.", "pynautobot.")``. The values are
frozen here, because no other baseline holds them.
"""

from __future__ import annotations

from typing import Any

import pytest

from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.service import failure_cause
from infrahub_sync.service.failure_cause import failure_class
from tests.declaration_sources import InMemoryDeclarationSource, packaged_declaration

# The table of `failure_cause` before spec 031, by the adapter that states each prefix now.
REQUEST_ERROR_MODULES = {"nautobot": ("pynautobot.",), "netbox": ("pynetbox.",)}


def test_the_packaged_declarations_state_the_request_error_modules_of_the_removed_table() -> None:
    stated = {
        name: packaged_declaration(name).request_error_modules
        for name in PACKAGED_DECLARATIONS.names()
        if packaged_declaration(name).request_error_modules
    }

    assert stated == REQUEST_ERROR_MODULES


def test_the_failure_cause_reads_the_prefixes_of_every_declaration_of_its_source() -> None:
    assert sorted(failure_cause._request_error_modules(PACKAGED_DECLARATIONS)) == ["pynautobot.", "pynetbox."]
    assert failure_cause._request_error_modules(InMemoryDeclarationSource()) == ()
    only_netbox = InMemoryDeclarationSource([packaged_declaration("netbox")])
    assert failure_cause._request_error_modules(only_netbox) == ("pynetbox.",)


def _request_error(module: str, status_code: int) -> Exception:
    """Return an exception named ``RequestError`` of ``module`` that carries a refused response as ``req``."""
    response: Any = type("Response", (), {"status_code": status_code})()
    error_type = type("RequestError", (Exception,), {"__module__": module})
    error = error_type("refused")
    error.req = response  # ty: ignore[unresolved-attribute]
    return error


@pytest.mark.parametrize(
    ("module", "status_code", "expected"),
    [
        ("pynetbox.core.query", 401, "token_rejected"),
        ("pynetbox.core.query", 403, "permission_missing"),
        ("pynautobot.core.query", 401, "token_rejected"),
        ("pynautobot.core.query", 403, "permission_missing"),
    ],
)
def test_a_request_error_of_a_declared_module_gives_the_failure_of_its_status(
    module: str, status_code: int, expected: str
) -> None:
    assert failure_class(_request_error(module, status_code), declarations=PACKAGED_DECLARATIONS) == expected


def test_a_request_error_of_a_module_that_no_declaration_states_is_not_read() -> None:
    error = _request_error("pynetbox.core.query", 401)

    assert failure_class(error, declarations=InMemoryDeclarationSource()) == "internal_error"
    other = _request_error("otherlibrary.core", 401)
    assert failure_class(other, declarations=PACKAGED_DECLARATIONS) == "internal_error"
