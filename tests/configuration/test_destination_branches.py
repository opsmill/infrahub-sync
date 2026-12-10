"""Destinations without branches (spec 036, T010, FR-012, FR-013).

Only the destination adapter named exactly `infrahub` has branches. For any other destination a
run computes no branch, and the configuration check reports `destination.settings.branch`.
"""

from __future__ import annotations

from typing import Any

import pytest

from infrahub_sync.configuration.runtime import (
    destination_branch,
    destination_has_branches,
    effective_destination_branch,
)
from infrahub_sync.configuration.validation import collect_findings
from tests.configuration.validation_configurations import configuration_data, sync_configuration
from tests.declaration_sources import InMemoryDeclarationSource, packaged_declaration, project_declaration
from tests.helpers.installed_destination import PEERINGMANAGER, parsed_destination_declaration


@pytest.mark.parametrize(
    ("name", "has_branches"),
    [("infrahub", True), (PEERINGMANAGER, False), ("my-infrahub", False), ("Infrahub", False)],
)
def test_only_the_destination_named_exactly_infrahub_has_branches(name: str, has_branches: bool) -> None:  # noqa: FBT001
    assert destination_has_branches(name) is has_branches


@pytest.mark.parametrize(
    ("settings", "run_branch"),
    [(None, None), ({}, "review"), ({"branch": "import"}, "review"), ({"branch": "import"}, None)],
)
def test_the_infrahub_destination_branch_is_the_effective_destination_branch(
    settings: dict[str, Any] | None, run_branch: str | None
) -> None:
    assert destination_branch(settings, "infrahub", run_branch) == effective_destination_branch(settings, run_branch)


@pytest.mark.parametrize("run_branch", [None, "review"])
def test_a_destination_without_branches_has_no_branch(run_branch: str | None) -> None:
    assert destination_branch({"branch": "import"}, PEERINGMANAGER, run_branch) is None


def _declarations() -> InMemoryDeclarationSource:
    return InMemoryDeclarationSource(
        [
            project_declaration("netbox"),
            packaged_declaration("infrahub"),
            parsed_destination_declaration(),
        ]
    )


def test_a_branch_setting_of_a_destination_without_branches_is_a_finding() -> None:
    data = configuration_data()
    data["configuration"]["destination"] = {
        "name": PEERINGMANAGER,
        "settings": {"url": "https://peering-manager.example", "auth_method": "none", "branch": "import"},
    }

    findings = collect_findings(sync_configuration(data), declarations=_declarations())

    assert ("destination-branch-unsupported", "/configuration/destination/settings/branch") in [
        (finding.code, finding.location) for finding in findings if finding.severity == "error"
    ]


def test_a_branch_setting_of_the_infrahub_destination_is_no_finding() -> None:
    data = configuration_data()
    data["configuration"]["destination"]["settings"]["branch"] = "import"

    findings = collect_findings(sync_configuration(data), declarations=_declarations())

    assert "destination-branch-unsupported" not in {finding.code for finding in findings}


def test_a_branch_setting_of_an_unknown_destination_reports_only_the_missing_adapter() -> None:
    data = configuration_data()
    data["configuration"]["destination"] = {"name": "Infrahub", "settings": {"branch": "import"}}

    findings = collect_findings(sync_configuration(data), declarations=_declarations())

    assert [
        (finding.code, finding.location)
        for finding in findings
        if finding.location.startswith("/configuration/destination")
    ] == [("missing-adapter", "/configuration/destination")]
