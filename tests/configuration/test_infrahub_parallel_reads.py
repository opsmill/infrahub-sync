"""Validate the read settings of an Infrahub adapter at registration."""

import pytest

from infrahub_sync.configuration import collect_findings
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from tests.configuration.validation_configurations import credential_configuration, credential_configuration_data


def _findings(role: str, setting: str, value: object) -> list[tuple[str, str]]:
    data = credential_configuration_data()
    config = data["configuration"]
    config["schema_mapping"] = [{"name": "DcimDevice", "mapping": "dcim.devices"}]
    config[role]["name"] = "infrahub"
    config[role]["settings"][setting] = value
    findings = collect_findings(credential_configuration(data), declarations=PACKAGED_DECLARATIONS)
    location = f"/configuration/{role}/settings/{setting}"
    return [(finding.code, finding.severity) for finding in findings if finding.location == location]


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize("setting", ["pagination_size", "max_concurrent_execution"])
@pytest.mark.parametrize(
    ("value", "valid"),
    [(1, True), (500, True), (5000, True), (0, False), (-1, False), (True, False), ("500", False), (2.5, False)],
)
def test_page_read_settings_must_be_integers_of_at_least_1(
    role: str, setting: str, value: object, *, valid: bool
) -> None:
    code = f"invalid-{setting.replace('_', '-')}"
    assert _findings(role, setting, value) == ([] if valid else [(code, "error")])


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
