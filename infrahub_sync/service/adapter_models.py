"""The answer models of the adapter routes (spec 031, contracts/http-api.md).

``adapter_actions`` builds them and ``adapter_routes`` declares them on the routes. The install
route takes ``AdapterSourceInstallRequest`` of the client models. No answer holds a byte of an
adapter file, a token or a value of a setting: the declaration is the only content of the file
that an answer shows.
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves the resource annotations at runtime.
from typing import Any, Literal

from pydantic import BaseModel, Field


class AdapterVersionResource(BaseModel):
    """One version of an adapter as the routes return it (contracts/http-api.md).

    ``registered_by`` holds an account identifier here; the answer shows the name of the account.
    ``kept`` is true while the file is in the object store (``state`` is ``registered``).
    ``active`` says whether it is the active version of its adapter. ``supports_this_sync_version``
    says whether ``sync_versions`` includes the version of the Sync API that answers.
    ``ready_workers`` is the number of sync workers that have the version, with its checksum, ready
    (FR-095, T251).
    """

    name: str
    version: str
    state: Literal["registered", "removed"]
    kept: bool
    active: bool
    origin: Literal["api"]
    sha256: str
    sync_versions: str
    supports_this_sync_version: bool
    registered_by: str
    registered_at: datetime
    ready_workers: int = Field(default=0, ge=0)


class AdapterVersionDetail(AdapterVersionResource):
    """One version of an adapter with the declaration of its file, as Sync read it."""

    declaration: dict[str, Any]


class AdapterSourceResource(BaseModel):
    """Where the file of a version came from, as the history entry copied it. Never a token.

    ``kind`` is ``adapter-source``: the Sync image carries no adapter (spec 031, T222).
    """

    kind: Literal["adapter-source"]
    adapter_source: str | None = None
    address: str | None = None
    reference: str | None = None
    directory: str | None = None
    commit: str | None = None


class ActiveAdapterVersionResource(BaseModel):
    """The active version of an adapter, its origin and source, and who made it active and when.

    ``origin_text`` is ``installed through the Sync API``. ``ready_workers`` is the number of sync
    workers that have the version ready (FR-095, T251).
    ``activated_by`` holds an account identifier here, or the reserved actor of a start; the
    answer shows its name.
    """

    version: str
    sha256: str
    origin: Literal["api"]
    origin_text: str
    source: AdapterSourceResource | None
    supports_this_sync_version: bool
    activated_by: str | None
    activated_at: datetime | None
    ready_workers: int = Field(default=0, ge=0)


class PendingInstallResource(BaseModel):
    """The install of a listed version that a start could not make, and its cause (FR-034, FR-097, T267).

    ``kind`` is ``install`` for the install of bootstrap and ``migration`` for the replacement of an
    active version that cannot run. ``version``, ``tag`` and ``commit`` are those of the list of
    maintained adapters. ``cause`` is the cause code of the last attempt, or the class name of an
    unexpected error; ``recorded_at`` is its time. The Sync API tries again every 300 seconds, and an
    install of the adapter through the Sync API ends it.
    """

    kind: Literal["install", "migration"]
    version: str
    tag: str
    commit: str
    cause: str
    recorded_at: datetime


class AdapterResource(BaseModel):
    """One adapter of the list: its active version, its kept versions, and its configurations.

    ``kept_versions`` holds each version whose file is kept, in the order of versions.
    ``configurations`` counts the configurations whose latest
    configuration version names the adapter. ``pending_install`` is the pending install of the
    adapter, or ``None``.
    """

    name: str
    active: ActiveAdapterVersionResource | None
    kept_versions: list[str]
    configurations: int
    pending_install: PendingInstallResource | None = None


class AdapterPage(BaseModel):
    """One page of adapters, by name. ``next_cursor`` is ``None`` on the last page."""

    items: list[AdapterResource]
    next_cursor: str | None = None


class AdapterNotValidConfiguration(BaseModel):
    """One configuration version that the history entry of the active version listed, not validated since."""

    config_id: str
    name: str | None
    registry_version: int


class AdapterDetail(AdapterResource):
    """One adapter with each of its versions, kept and removed, and the configurations that are not valid."""

    versions: list[AdapterVersionResource]
    configurations_not_valid: list[AdapterNotValidConfiguration]


class AdapterHistoryItem(BaseModel):
    """One install or install by a start. ``actor`` is shown as the name of the account."""

    history_id: str
    action: Literal["install", "start"]
    version: str
    previous_version: str | None
    sha256: str
    actor: str
    recorded_at: datetime
    reason: str | None
    source: AdapterSourceResource
    invalid_configurations: int
    file_kept: bool


class AdapterHistoryPage(BaseModel):
    """One page of the history of an adapter, newest first."""

    items: list[AdapterHistoryItem]
    next_cursor: str | None = None


class AdapterActionTarget(BaseModel):
    """The adapter version of an install. ``sha256`` is ``None`` for a check of a source."""

    name: str
    version: str
    sha256: str | None


class AdapterScheduleUse(BaseModel):
    """One schedule, not deleted, that names a configuration version."""

    schedule_id: str
    name: str


class AdapterActionVersion(BaseModel):
    """One configuration version that the action validated and that has an error finding."""

    registry_version: int
    latest: bool
    schedules: list[AdapterScheduleUse] = Field(default_factory=list)


class AdapterActionFinding(BaseModel):
    """One finding of the warning: no message and no value of a setting."""

    registry_version: int
    severity: Literal["error", "warning"]
    code: str
    location: str


class AdapterActionConfiguration(BaseModel):
    """One configuration of the warning of FR-053, with its versions that are not valid, the highest first."""

    config_id: str
    name: str | None
    versions: list[AdapterActionVersion]
    findings: list[AdapterActionFinding]


class AdapterActionSummary(BaseModel):
    """The number of configurations that the action validated, and of those that are not valid."""

    validated: int
    not_valid: int


class AdapterActionAnswer(BaseModel):
    """The answer of an install (contracts/http-api.md).

    With ``check``, ``history_id`` is ``None`` and nothing changed. ``history_id`` is also
    ``None`` for an install of the version that is active already.
    """

    adapter: AdapterActionTarget
    previous_version: str | None
    check: bool
    history_id: str | None
    configurations_not_valid: list[AdapterActionConfiguration]
    summary: AdapterActionSummary
    libraries_checked: bool
