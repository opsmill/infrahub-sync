"""Validate the read settings of an Infrahub adapter at registration."""

import pytest

from infrahub_sync.configuration import collect_findings
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from tests.configuration.validation_packages import credential_package, credential_package_data


def _findings(role: str, setting: str, value: object) -> list[tuple[str, str]]:
    data = credential_package_data()
    config = data["configuration"]
    config["schema_mapping"] = [{"name": "DcimDevice", "mapping": "dcim.devices"}]
    config[role]["name"] = "infrahub"
    config[role]["settings"][setting] = value
    findings = collect_findings(credential_package(data), declarations=PACKAGED_DECLARATIONS)
    location = f"/configuration/{role}/settings/{setting}"
    return [(finding.code, finding.severity) for finding in findings if finding.location == location]


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, []),
        (False, []),
        ("false", [("invalid-parallel-reads", "error")]),
        (0, [("invalid-parallel-reads", "error")]),
    ],
)
def test_parallel_reads_must_be_a_boolean(role: str, value: object, expected: list[tuple[str, str]]) -> None:
    assert _findings(role, "parallel_reads", value) == expected


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (500, []),
        (1, []),
        (1000, []),
        (0, [("invalid-pagination-size", "error")]),
        (1001, [("invalid-pagination-size", "error")]),
        (True, [("invalid-pagination-size", "error")]),
        ("500", [("invalid-pagination-size", "error")]),
        (50.0, [("invalid-pagination-size", "error")]),
    ],
)
def test_pagination_size_must_be_an_integer_from_1_to_1000(
    role: str, value: object, expected: list[tuple[str, str]]
) -> None:
    assert _findings(role, "pagination_size", value) == expected


@pytest.mark.parametrize(
    ("role", "kinds", "expected"),
    [
        # 3.0.0a7 shipped the list: a valid one still registers, and has no effect.
        ("destination", ["DcimDevice"], []),
        ("destination", [], []),
        ("destination", ["UnknownKind"], [("invalid-parallel-read-kinds", "error")]),
        ("destination", "DcimDevice", [("invalid-parallel-read-kinds", "error")]),
        ("source", ["DcimDevice"], [("invalid-parallel-read-kinds", "error")]),
    ],
)
def test_parallel_read_kinds_is_deprecated(role: str, kinds: object, expected: list[tuple[str, str]]) -> None:
    assert _findings(role, "parallel_read_kinds", kinds) == expected
