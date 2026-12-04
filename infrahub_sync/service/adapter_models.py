"""The answer models of the adapter routes (spec 031, contracts/http-api.md).

``adapter_actions`` builds them and ``adapter_routes`` declares them on the routes. The install
routes take the bytes of an adapter file or of a source archive as their body, so they have no
request model. The request
model of an activation is ``AdapterActivateRequest`` of ``infrahub_sync.client.models``. No answer holds a byte of an adapter
file, a token or a value of a setting: the declaration is the only content of the file that an
answer shows.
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
    """

    name: str
    version: str
    state: Literal["registered", "removed"]
    kept: bool
    active: bool
    origin: Literal["api", "image"]
    sha256: str
    size_bytes: int
    python_tag: str
    platform: str
    sync_versions: str
    supports_this_sync_version: bool
    registered_by: str
    registered_at: datetime


class AdapterVersionDetail(AdapterVersionResource):
    """One version of an adapter with the declaration of its file, as Sync read it."""

    declaration: dict[str, Any]


class AdapterSourceResource(BaseModel):
    """Where the file of a version came from, as the history entry copied it. Never a token.

    ``kind`` is ``archive``, ``adapter-source``, ``file`` or ``image``. ``sha256`` is the checksum
    of a source archive. The other fields are set for an adapter source only.
    """

    kind: Literal["archive", "adapter-source", "file", "image"]
    sha256: str | None = None
    adapter_source: str | None = None
    address: str | None = None
    reference: str | None = None
    directory: str | None = None
    commit: str | None = None


class ActiveAdapterVersionResource(BaseModel):
    """The active version of an adapter, its origin and source, and who made it active and when.

    ``origin_text`` is ``from the Sync image`` or ``installed through the Sync API``.
    ``activated_by`` holds an account identifier here, or the reserved actor of a start; the
    answer shows its name. ``reserved_name_override`` is true when the history entry that made the
    version active records a prebuilt file installed under a reserved name with the option
    ``allow_reserved_name`` (decision of 2026-12-01).
    """

    version: str
    sha256: str
    origin: Literal["api", "image"]
    origin_text: str
    source: AdapterSourceResource | None
    supports_this_sync_version: bool
    activated_by: str | None
    activated_at: datetime | None
    reserved_name_override: bool = False


class AdapterResource(BaseModel):
    """One adapter of the list: its active version, its kept versions, and its configurations.

    ``kept_versions`` holds each version whose file is kept, in the order of versions.
    ``newer_maintained_version`` is the version that a start added and that is ordered after the
    active version, or ``None``. ``configurations`` counts the configurations whose latest
    configuration version names the adapter.
    """

    name: str
    active: ActiveAdapterVersionResource | None
    kept_versions: list[str]
    newer_maintained_version: str | None
    configurations: int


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
    """One install, activation or activation by a start. ``actor`` is shown as the name of the account.

    ``reserved_name_override`` is true for a prebuilt file installed under a reserved name with the
    option ``allow_reserved_name``, and for an activation of such a version (decision of 2026-12-01).
    """

    history_id: str
    action: Literal["install", "activate", "start"]
    version: str
    previous_version: str | None
    sha256: str
    actor: str
    recorded_at: datetime
    reason: str
    source: AdapterSourceResource
    build_job_id: str | None
    invalid_configurations: int
    file_kept: bool
    reserved_name_override: bool = False


class AdapterHistoryPage(BaseModel):
    """One page of the history of an adapter, newest first."""

    items: list[AdapterHistoryItem]
    next_cursor: str | None = None


class AdapterActionTarget(BaseModel):
    """The adapter version of an install or an activation. ``sha256`` is ``None`` for a check of a source."""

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
    """The answer of an install and of an activation (contracts/http-api.md).

    With ``check``, ``history_id`` is ``None`` and nothing changed. ``history_id`` is also
    ``None`` for an install of the version that is active already. ``reserved_name_override`` is
    true when the install of a prebuilt file was accepted under a reserved name because of the
    option ``allow_reserved_name``, and for an activation of such a version (decision of 2026-12-01).
    """

    adapter: AdapterActionTarget
    previous_version: str | None
    check: bool
    history_id: str | None
    configurations_not_valid: list[AdapterActionConfiguration]
    summary: AdapterActionSummary
    libraries_checked: bool
    reserved_name_override: bool = False


class BuildJobAdapter(BaseModel):
    """The adapter that a build job builds, once its declaration was read.

    ``sha256`` is the checksum of the adapter file, set once the job built it.
    """

    name: str
    version: str
    sha256: str | None = None


class BuildJobResource(BaseModel):
    """One build job (contracts/http-api.md, ``GET /api/adapter-builds/{build_job_id}``).

    ``cause`` and ``message`` are set for ``failed``; ``message`` is a fixed text of Sync for the
    cause, with the name and the version of a library or the address of a package index when the
    cause names one, and never output of a process or a credential. ``install`` is ``None`` until
    the install that follows the build ends; it then holds the answer of the install, or its
    refusal as an error envelope. ``requested_by`` holds an account identifier here; the answer
    shows the name of the account.
    """

    build_job_id: str
    state: Literal["waiting", "building", "built", "failed"]
    cause: str | None
    message: str | None
    adapter: BuildJobAdapter | None
    source: AdapterSourceResource
    check: bool
    requested_by: str
    requested_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    install: dict[str, Any] | None
