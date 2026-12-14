"""The refusals of a resume's existence check (spec 040, T007; research R10).

Each is raised before any write, so it carries `wrote = False`, and each is an operational
failure of the apply loop, so the engine records it as the failed operation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub_sync.plan.errors import (
    CreateKeyAmbiguousError,
    CreateKeyUnfilterableError,
    CreateNodeExistsError,
    PlanArtifactError,
)
from infrahub_sync.potenda import OPERATIONAL_APPLY_FAILURES

if TYPE_CHECKING:
    from collections.abc import Callable


def _ambiguous() -> CreateKeyAmbiguousError:
    return CreateKeyAmbiguousError(kind="DcimDevice", key={"name": "edge-01"}, count=3)


def _unfilterable() -> CreateKeyUnfilterableError:
    return CreateKeyUnfilterableError(kind="DcimInterface", component="device")


def _exists() -> CreateNodeExistsError:
    return CreateNodeExistsError(kind="DcimDevice", key={"name": "edge-01"}, node_id="18f3-node")


@pytest.mark.parametrize("build", [_ambiguous, _unfilterable, _exists], ids=["ambiguous", "unfilterable", "exists"])
def test_each_refusal_is_proven_not_written_and_operational(build: Callable[[], PlanArtifactError]) -> None:
    error = build()

    assert isinstance(error, PlanArtifactError)
    assert isinstance(error, OPERATIONAL_APPLY_FAILURES)
    assert error.wrote is False
    assert error.next_action


def test_the_ambiguous_key_refusal_names_the_kind_the_key_and_the_count() -> None:
    message = str(_ambiguous())

    assert "DcimDevice" in message
    assert "name=edge-01" in message
    assert "3" in message


def test_the_unfilterable_key_refusal_names_the_kind_and_the_component() -> None:
    message = str(_unfilterable())

    assert "DcimInterface" in message
    assert "device" in message


def test_the_existing_node_refusal_says_the_node_was_not_written_by_this_import() -> None:
    """Spec D13: a resume updates a found node only when this import wrote it."""
    error = _exists()
    message = str(error)

    assert "DcimDevice" in message
    assert "name=edge-01" in message
    assert "18f3-node" in message
    assert "exists in Infrahub" in message
    assert "not written by this import" in message
    assert "new plan records it as an update" in message
    assert (error.kind, error.node_id) == ("DcimDevice", "18f3-node")
