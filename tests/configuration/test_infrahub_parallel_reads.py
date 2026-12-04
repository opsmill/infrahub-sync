"""Validate the destination kinds selected for parallel reads at registration."""

import pytest

from infrahub_sync.configuration import collect_findings
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from tests.configuration.validation_packages import credential_package, credential_package_data


@pytest.mark.parametrize(
    ("role", "kinds", "accepted"),
    [
        ("destination", ["DcimDevice"], True),
        ("destination", [], True),
        ("destination", ["UnknownKind"], False),
        ("destination", "DcimDevice", False),
        ("source", ["DcimDevice"], False),
    ],
)
def test_parallel_read_kinds_must_name_mapped_destination_kinds(role: str, kinds: object, *, accepted: bool) -> None:
    data = credential_package_data()
    config = data["configuration"]
    config["schema_mapping"] = [{"name": "DcimDevice", "mapping": "dcim.devices"}]
    config[role]["name"] = "infrahub"
    config[role]["settings"]["parallel_read_kinds"] = kinds
    findings = collect_findings(credential_package(data), declarations=PACKAGED_DECLARATIONS)
    location = f"/configuration/{role}/settings/parallel_read_kinds"
    assert [finding.code for finding in findings if finding.location == location] == (
        [] if accepted else ["invalid-parallel-read-kinds"]
    )
