"""The body of the ``destination-check`` stage of the service flow (spec 036, FR-022, T028, T032).

A sync worker runs one destination check job: the check of a configuration against its destination
schema that a person asked for from the configuration page or with ``configs validate --branch`` or
``--destination``. ``flow.py`` claims the job with the proof of the flow run and records the outcome;
this module does the check in between:

1. it reads the sync configuration that the job checks (the sync configuration of the job, or the stored version);
2. for a destination adapter outside Sync, it loads the active version of the installed adapter with
   no run (spec 031, T281), installing it from its stored source when this worker does not hold it,
   as a run does, and takes the class method ``read_destination_schema`` of its adapter class. The
   Infrahub destination keeps the schema read of Sync (FR-007);
3. when the destination names a stored credential, it asks the Sync API for that credential, with the
   proof of the claim (constitution 4.1.0, Principle VI);
4. it runs the checks that the Sync API ran before checks became jobs, through ``configs.check_configuration``
   or ``configs.validate`` with the destination checks, so the findings are the same;
5. it returns the body of the result, its findings redacted with the redaction registry of the flow
   run, which holds the released values.

A credential that the Sync API cannot read or that does not serve the destination becomes the
finding ``destination-schema-read-failed`` with the read result ``credentials``, as before. A worker
that cannot load the adapter, or cannot get an answer from the Sync API, fails the job with a failure
type and no text of the destination. When the adapter cannot be loaded and the checks that read no
destination find an error, the job ends with those findings instead, so the cause is shown.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

import structlog

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES
from infrahub_sync.adapter_files.loading import (
    AdapterLoadError,
    AdapterLoadStepError,
    load_destination_adapter,
    release_loaded_adapters,
)
from infrahub_sync.configuration import parse_stored_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DestinationSchemaReadError
from infrahub_sync.configuration.schema_validation import DestinationSchemaOptions
from infrahub_sync.product_store import configs
from infrahub_sync.runtime_schema import worker as runtime_schema_worker
from infrahub_sync.runtime_schema.errors import RuntimeSchemaError
from infrahub_sync.runtime_schema.worker import RegisteredDestinationClasses

from .credential_client import CredentialUnavailableError, release_check_credentials
from .settings import CredentialSettingsError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from infrahub_sync.adapter_files.loading import AdapterLoadSettings
    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.configuration.capabilities import DestinationSchemaAccessor
    from infrahub_sync.product_store import ProductProjection
    from infrahub_sync.product_store.destination_checks import CheckFailure, DestinationCheckJob

    from .credential_client import ReleasedBlock

logger = structlog.get_logger(__name__)

# The refusals of the Sync API that mean the stored credential cannot serve the destination: the
# check reports them as a read failure, as the synchronous check did. Any other refusal fails the job.
_CREDENTIAL_CODES: Final = frozenset(
    {
        "credential-not-found",
        "credential-field-missing",
        "credential-method-unknown",
        "credential-undecryptable",
        "credential-key-not-configured",
        "credential-format-removed",
    }
)
_UNREADABLE_CREDENTIAL: Final = "the stored credential of the destination cannot be read"
_INTERNAL_ERROR: Final[CheckFailure] = "internal_error"
_ADAPTER_UNAVAILABLE: Final[CheckFailure] = "adapter_unavailable"
_CREDENTIAL_UNAVAILABLE: Final[CheckFailure] = "credential_unavailable"


class DestinationCheckFailedError(Exception):
    """The job cannot give a result; ``failure`` is its failure type. The message holds no destination text."""

    def __init__(self, failure: CheckFailure) -> None:
        super().__init__(failure)
        self.failure: CheckFailure = failure


def _sync_configuration(projection: ProductProjection, job: DestinationCheckJob) -> SyncConfiguration:
    """Return the sync configuration that the job checks.

    Raises:
        DestinationCheckFailedError: ``internal_error`` when the stored version or sync configuration cannot be read.
    """
    content: Mapping[str, Any] | None = job.sync_configuration
    if content is None and job.config_id is not None and job.registry_version is not None:
        stored = projection.lookup_configuration_version(job.config_id, job.registry_version).value
        content = None if stored is None else stored.declared_content
    if content is None:
        raise DestinationCheckFailedError(_INTERNAL_ERROR)
    return parse_stored_sync_configuration(dict(content)).sync_configuration


def _schema_read(
    projection: ProductProjection,
    sync_configuration: SyncConfiguration,
    *,
    scratch: Path,
    settings: AdapterLoadSettings,
) -> DestinationSchemaAccessor | None:
    """Return the schema read of a destination adapter outside Sync, loaded with no run; ``None`` for Infrahub.

    Raises:
        DestinationCheckFailedError: ``adapter_unavailable`` when the adapter cannot be loaded or has
            no schema read.
    """
    destination = sync_configuration.configuration.destination
    if destination.name in SYNC_ADAPTER_NAMES:
        return None
    try:
        loaded = load_destination_adapter(
            projection,
            run_id=None,
            sync_configuration=sync_configuration,
            scratch=scratch,
            settings=settings,
            declarations=PACKAGED_DECLARATIONS,
        )
        if loaded is None:
            return None
        return runtime_schema_worker.registered_destination_schema_read(
            destination,
            RegisteredDestinationClasses(
                adapter_class=loaded.adapter_class, model_base=loaded.model_base, declaration=loaded.declaration
            ),
        )
    except (AdapterLoadError, AdapterLoadStepError, ValueError, RuntimeSchemaError) as error:
        # `AdapterSettingsError` is a `ValueError`; `UnsupportedDestinationProfileError` is a
        # `RuntimeSchemaError`. Only the class of the error is logged: its text can name a path.
        logger.warning(
            "destination_check.adapter_unavailable",
            adapter=destination.name,
            error_type=type(error).__name__,
            cause=getattr(error, "code", None),
        )
        raise DestinationCheckFailedError(_ADAPTER_UNAVAILABLE) from None


def _credential_reader(
    job: DestinationCheckJob, flow_run_id: str, release: Callable[[str, str], Mapping[str, ReleasedBlock]]
) -> Callable[[str], Mapping[str, str]] | None:
    """Return the reader of the destination credential that the Sync API releases to this claim, or ``None``.

    The Sync API is asked once, before the checks, and only when the destination names a credential.

    Raises:
        DestinationCheckFailedError: ``credential_unavailable`` when the Sync API cannot be reached, or
            refuses the claim.
    """
    if job.credential_name is None:
        return None
    try:
        released = release(job.check_id, flow_run_id)
    except CredentialUnavailableError as error:
        if error.code not in _CREDENTIAL_CODES:
            logger.warning("destination_check.credential_unavailable", check_id=job.check_id, code=error.code)
            raise DestinationCheckFailedError(_CREDENTIAL_UNAVAILABLE) from None
        logger.warning("destination_check.credential_unreadable", check_id=job.check_id, code=error.code)
        released = {}
    except CredentialSettingsError:
        raise DestinationCheckFailedError(_CREDENTIAL_UNAVAILABLE) from None
    block = released.get("destination")
    fields = None if block is None or block.name != job.credential_name else dict(block.fields)

    def read(name: str) -> Mapping[str, str]:
        if fields is None or name != job.credential_name:
            raise DestinationSchemaReadError(_UNREADABLE_CREDENTIAL, reason="credentials")
        return fields

    return read


def _findings(findings: Sequence[Any], secrets: Sequence[str]) -> list[dict[str, Any]]:
    return [configs.redact_finding(finding, secrets).model_dump(mode="json") for finding in findings]


def run_destination_check(  # pylint: disable=too-many-arguments
    projection: ProductProjection,
    job: DestinationCheckJob,
    *,
    flow_run_id: str,
    scratch: Path,
    settings: AdapterLoadSettings,
    secrets: Sequence[str],
    release: Callable[[str, str], Mapping[str, ReleasedBlock]] = release_check_credentials,
) -> dict[str, Any]:
    """Run one claimed destination check job and return the body of its result, before paging.

    ``settings`` are the loading settings of this worker, with the install from a stored source.
    ``secrets`` is the redaction registry of the flow run; the released values are added to it
    before they are used. What the job loaded leaves the process before this returns.

    A destination adapter that cannot be loaded fails the job with ``adapter_unavailable``, unless
    the checks that read no destination find an error, for example ``missing-adapter`` or
    ``adapter-role-mismatch``: the job then ends with those findings, the destination not read,
    so the person sees what to fix.

    Raises:
        DestinationCheckFailedError: the job cannot give a result.
    """
    try:
        sync_configuration = _sync_configuration(projection, job)
    except configs.ConfigsError:
        raise DestinationCheckFailedError(_INTERNAL_ERROR) from None
    try:
        try:
            schema_read = _schema_read(projection, sync_configuration, scratch=scratch, settings=settings)
        except DestinationCheckFailedError as failed:
            # No credential is asked for: nothing reads the destination. A check that cannot run
            # either keeps the failure of the load, the cause the person can act on.
            try:
                unread = _checked(projection, job, DestinationSchemaOptions(branch=job.branch), secrets)
            except DestinationCheckFailedError:
                raise failed from None
            if not any(finding.get("severity") == "error" for finding in unread["findings"]):
                raise failed from None
            return unread
        options = DestinationSchemaOptions(
            branch=job.branch,
            credential_values=_credential_reader(job, flow_run_id, release),
            schema_read=schema_read,
        )
        return _checked(projection, job, options, secrets)
    finally:
        release_loaded_adapters()


def _checked(
    projection: ProductProjection, job: DestinationCheckJob, options: DestinationSchemaOptions, secrets: Sequence[str]
) -> dict[str, Any]:
    """Run the checks of the job with ``options`` and return the body of its result, before paging.

    Raises:
        DestinationCheckFailedError: ``internal_error`` when the check is refused.
    """
    try:
        if job.kind == "configuration":
            assert job.sync_configuration is not None
            checked = configs.check_configuration(
                sync_configuration=dict(job.sync_configuration),
                projection=projection,
                destination_schema=options,
                secrets=secrets,
                declarations=PACKAGED_DECLARATIONS,
            )
            return {
                "configuration_checksum": checked.configuration_checksum,
                "name": checked.name,
                "declared_content": checked.declared_content,
                "destination_read": checked.destination_read,
                "destination_schema_fingerprint": checked.destination_schema_fingerprint,
                "findings": _findings(checked.findings, secrets),
            }
        assert job.config_id is not None
        assert job.registry_version is not None
        report = configs.validate(
            config_id=job.config_id,
            registry_version=job.registry_version,
            projection=projection,
            destination_schema=options,
            secrets=secrets,
            declarations=PACKAGED_DECLARATIONS,
        )
    except configs.ConfigsError as error:
        logger.warning("destination_check.check_refused", check_id=job.check_id, error_type=type(error).__name__)
        raise DestinationCheckFailedError(_INTERNAL_ERROR) from None
    return {
        "config_id": report.config_id,
        "registry_version": report.registry_version,
        "configuration_checksum": report.configuration_checksum,
        "destination_schema_fingerprint": report.destination_schema_fingerprint,
        "findings": _findings(report.findings, secrets),
    }
