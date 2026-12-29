"""Converge the durable objects one deployment needs, and change nothing else.

This is the one-off job a Compose deployment runs before its API and its worker
start: the product schema, the artifact bucket, the Prefect process work pool of
runs, the installed service deployment, the Prefect schedule of each stored schedule, which the
match step makes equal to the store. Everything here is safe to repeat — a second run
observes what the first created and, apart from Prefect schedules that differ from the
store, writes nothing.

The bootstrap record is the last step: the Sync version and the service work pool
this run set up. The API and the worker read it when they start and refuse to start
when it is missing or names another version or pool (`start_check`). A repeated
run for the same version and pool leaves the record as it is.

The configuration registry is not one of those objects. A deployment converges
infrastructure and starts empty; which sync configuration it runs is a decision an operator
makes through the API, and one nothing here may make for them.

The Sync image carries no adapter, so bootstrap installs no adapter version (spec 031,
FR-004, T222).

Two further boundaries are deliberate. Nothing in the long-running services does
any of this: an API or a worker that converged bootstrap state on startup would
make every restart a write, and would give two processes racing claims on the
same objects. And every failure leaves through one fixed family name, because
this job's inputs are credentials and endpoints and its provider errors carry
them.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import re
import socket
import uuid
from enum import Enum
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import boto3
import botocore.session
import structlog
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, InvalidRegionError
from packaging.version import InvalidVersion, Version
from prefect.client.orchestration import get_client
from prefect.client.schemas.actions import WorkPoolCreate
from prefect.exceptions import ObjectNotFound
from prefect.settings import get_current_settings
from prefect.workers.process import ProcessWorker

from infrahub_sync.log import configure_service_logging
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    DuplicateArtifactError,
    DuplicateConfigurationNamesError,
    EarlierProductDatabaseError,
    ProductStoreProviderError,
    read_bootstrap_record,
    read_setup_hash,
)

from .compatibility import installed_server_version
from .deploy import WORK_POOL_ENV, deployment_definition
from .deploy import main as apply_deployment
from .orchestration import PrefectOrchestration
from .schedules import match_prefect_schedules
from .storage import (
    DEFAULT_S3_ADDRESSING_STYLE,
    DEFAULT_S3_PREFIX,
    S3_ADDRESSING_STYLE_ENV,
    S3_BUCKET_ENV,
    S3_ENDPOINT_ENV,
    S3_PREFIX_ENV,
    S3_REGION_ENV,
    SDK_ADDRESSING_STYLE,
    Boto3S3Client,
    EndpointSettingError,
    s3_client_arguments,
    s3_key_prefix,
    service_product_projection,
)
from .trust_store import TrustStoreError, install_custom_ca_bundle

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from infrahub_sync.product_store import BootstrapRecord, DBAPIConnection, ProductProjection

# Named, not `__name__`: the Compose file runs this module with `python -m`, where `__name__`
# is `__main__`. That logger is outside the `infrahub_sync` package logger, so it would not get
# the INFO level that `configure_service_logging` sets, and every progress line would be dropped.
LOGGER_NAME = "infrahub_sync.service.bootstrap"
logger = structlog.get_logger(LOGGER_NAME)

# The pool type this deployment's worker joins. Prefect's own process worker
# supplies the template, so a pool created here is the one `prefect work-pool
# create --type process` would have made.
PROCESS_POOL_TYPE = "process"

# The exact object-store responses that mean the bucket is already there. Any
# other client error is a real failure, and is reported as one.
_BUCKET_PRESENT = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})
# The exact answers to `HeadBucket` that mean the bucket is absent.
_BUCKET_ABSENT_CODES = frozenset({"NoSuchBucket", "NotFound"})
_HTTP_NOT_FOUND = 404
_HTTP_FORBIDDEN = 403
_HTTP_NOT_IMPLEMENTED = 501
# The region in which the S3 API takes no location constraint.
_DEFAULT_REGION = "us-east-1"
# The bundled store's service name in the Compose file.
BUNDLED_STORE_HOST = "object-store"
# Where the create-only check writes, under the deployment's key prefix.
CREATE_ONLY_CHECK_PATH = ".infrahub-sync/bootstrap-check"
# The limits of one object store request of the setup, in seconds and in attempts (spec 041, research R5).
OBJECT_STORE_CONNECT_LIMIT = 3
OBJECT_STORE_READ_LIMIT = 5
OBJECT_STORE_ATTEMPTS = 3
# The limit of each Prefect step, in seconds. Prefect's client retries for minutes against a server that
# accepts connections and never answers.
WORK_POOL_LIMIT = 10.0
DEPLOYMENT_LIMIT = 30.0
SCHEDULED_RUNS_LIMIT = 20.0
# The work pool of a Sync API whose setting is absent (`serve.build_app`), and so the one its record is compared with.
_DEFAULT_WORK_POOL = "default"
# The user name and the password of an address, with or without its scheme: all before the last `@` of the host part.
_USERINFO = re.compile(r"^((?:[^/?#]*//)?)[^/?#]*@")


# Every way this job can fail, named. The family is the whole public message:
# each input it reads is an endpoint or a credential, and the providers
# underneath render both into their own exception text.
OBJECT_STORE_UNAVAILABLE = "object-store-unavailable"
WORK_POOL_UNAVAILABLE = "work-pool-unavailable"
WORK_POOL_CONFLICT = "work-pool-conflict"
DEPLOYMENT_FAILED = "deployment-failed"
PRODUCT_STORE_UNAVAILABLE = "product-store-unavailable"
SETTING_MISSING = "required-setting-missing"
OBJECT_STORE_ENDPOINT_INVALID = "object-store-endpoint-invalid"
BUNDLED_OBJECT_STORE_NOT_LEFT_OUT = "bundled-object-store-not-left-out"
OBJECT_STORE_ENDPOINT_NOT_SET = "object-store-endpoint-not-set"
OBJECT_STORE_ACCESS_REFUSED = "object-store-access-refused"
OBJECT_STORE_UNSUPPORTED = "object-store-unsupported"
OBJECT_STORE_SETTING_INVALID = "object-store-setting-invalid"
BOOTSTRAP_RECORD_FAILED = "bootstrap-record-failed"
# The product database was created by an earlier build. Infrahub Sync does not upgrade a product
# database in place, so the database must be replaced with a new, empty one.
PRODUCT_DATABASE_FROM_EARLIER_BUILD = "product-database-from-earlier-build"
SCHEDULES_NOT_MATCHED = "schedules-not-matched"


class BootstrapError(RuntimeError):
    """One fixed, secret-safe bootstrap failure family.

    The message is the family name and nothing else. Every input this job reads
    is an endpoint or a credential, and the providers underneath render both into
    their exception text, so no provider detail crosses this boundary.
    """

    def __init__(self, family: str) -> None:
        super().__init__(family)
        self.family = family


class RecordComparison(Enum):
    """What the stored bootstrap record and setup hash mean for a start of the Sync API."""

    MATCH = "match"
    LATER_VERSION = "later-version"
    SETUP_NEEDED = "setup-needed"


def compute_setup_hash(*, environ: Mapping[str, str] | None = None) -> str:
    """Return the SHA-256 of the settings and the deployment definition that a setup depends on (spec 041, FR-003).

    A start compares it with the hash that the last setup stored. Each value is the one that takes
    effect, after the defaults, and none is a credential. The function sends no request and refuses
    nothing: a setting that is absent or not valid gives another hash, and the setup then refuses it
    with its own failure family.
    """
    values: Mapping[str, str] = os.environ if environ is None else environ
    endpoint = values.get(S3_ENDPOINT_ENV)
    default_style = SDK_ADDRESSING_STYLE if endpoint is None else DEFAULT_S3_ADDRESSING_STYLE
    prefect_api_url = get_current_settings().api.url
    inputs = {
        # The setup refuses an endpoint with a user name or a password. The mark keeps its hash
        # apart from the one of the same endpoint without them, so that the setup runs and refuses it.
        "s3_endpoint": None if endpoint is None else _USERINFO.sub(r"\1***@", endpoint),
        "s3_bucket": values.get(S3_BUCKET_ENV),
        "s3_prefix": values.get(S3_PREFIX_ENV, DEFAULT_S3_PREFIX).strip("/"),
        "s3_region": values.get(S3_REGION_ENV),
        "s3_addressing_style": values.get(S3_ADDRESSING_STYLE_ENV, default_style),
        "prefect_api_url": None if prefect_api_url is None else _USERINFO.sub(r"\1", prefect_api_url),
        "work_pool": values.get(WORK_POOL_ENV, _DEFAULT_WORK_POOL),
        "deployment": deployment_definition(),
    }
    return hashlib.sha256(canonical_json_bytes(inputs)).hexdigest()


def read_setup_state(connection: DBAPIConnection) -> tuple[BootstrapRecord | None, str | None]:
    """Return the stored bootstrap record and setup hash, each None when there is none.

    Raises:
        BootstrapError: ``bootstrap-record-failed`` when the stored row is not a record, and
            ``product-store-unavailable`` when the database does not answer the read.
    """
    try:
        return read_bootstrap_record(connection), read_setup_hash(connection)
    except ProductStoreProviderError:
        raise BootstrapError(PRODUCT_STORE_UNAVAILABLE) from None
    except ValueError:
        # The record model quotes the stored values that it refuses.
        raise BootstrapError(BOOTSTRAP_RECORD_FAILED) from None


def compare_record(
    record: BootstrapRecord | None, stored_hash: str | None, *, sync_version: str, work_pool: str, setup_hash: str
) -> RecordComparison:
    """Compare the stored record and hash with the version, the work pool and the hash of this start.

    The same version means the same text, as in the start check of the worker. Another text is
    ordered as a version, so that `3.0.0a10` is later than `3.0.0a8`.

    Raises:
        BootstrapError: ``bootstrap-record-failed`` when the stored version is not a PEP 440 version.
    """
    if record is None:
        return RecordComparison.SETUP_NEEDED
    if record.sync_version == sync_version:
        matches = record.work_pool == work_pool and stored_hash == setup_hash
        return RecordComparison.MATCH if matches else RecordComparison.SETUP_NEEDED
    try:
        later = Version(record.sync_version) > Version(sync_version)
    except InvalidVersion:
        raise BootstrapError(BOOTSTRAP_RECORD_FAILED) from None
    return RecordComparison.LATER_VERSION if later else RecordComparison.SETUP_NEEDED


def _resolves(host: str) -> bool:
    """Report whether a host name resolves on this container's networks.

    The name is looked up as an absolute name, with a trailing dot, so the resolver does not
    try the search domains the container inherits from the Docker host: a site record such as
    `object-store.<search domain>` must not read as the bundled store running.
    """
    try:
        socket.getaddrinfo(f"{host.rstrip('.')}.", None)
    except OSError:
        return False
    return True


def check_store_settings(endpoint: str | None, *, resolves: Callable[[str], bool] = _resolves) -> None:
    """Refuse an object store endpoint that does not agree with the bundled store setting.

    The bundled store runs exactly when its service name resolves. It takes the deployment's
    S3 keys as its own root credential, so an external endpoint while it runs means it holds
    the external store's credential. A left-out bundled store with the endpoint still naming
    it means no store answers. Both are refused before any S3 request, by name only.
    """
    host = urlsplit(endpoint).hostname if endpoint else None
    bundled_runs = resolves(BUNDLED_STORE_HOST)
    if host == BUNDLED_STORE_HOST and not bundled_runs:
        raise BootstrapError(OBJECT_STORE_ENDPOINT_NOT_SET)
    if host != BUNDLED_STORE_HOST and bundled_runs:
        raise BootstrapError(BUNDLED_OBJECT_STORE_NOT_LEFT_OUT)


def _status(error: ClientError) -> int | None:
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return status if isinstance(status, int) else None


def _refusal(error: ClientError) -> BootstrapError:
    """Name the failure family of one store answer: a refused credential, a missing feature, or neither."""
    status = _status(error)
    if status == _HTTP_FORBIDDEN:
        return BootstrapError(OBJECT_STORE_ACCESS_REFUSED)
    if status == _HTTP_NOT_IMPLEMENTED or error.response.get("Error", {}).get("Code") == "NotImplemented":
        return BootstrapError(OBJECT_STORE_UNSUPPORTED)
    return BootstrapError(OBJECT_STORE_UNAVAILABLE)


def converge_bucket(client: Any, bucket: str, region: str | None = None) -> bool:
    """Create the artifact bucket only when the store reports it absent. Return whether this call made it.

    Checking first lets a credential that may read and write objects but not create buckets
    complete against a bucket the team already created.
    """
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if _status(error) != _HTTP_NOT_FOUND and code not in _BUCKET_ABSENT_CODES:
            raise _refusal(error) from None
    except BotoCoreError:
        raise BootstrapError(OBJECT_STORE_UNAVAILABLE) from None
    else:
        return False
    settings: dict[str, Any] = {}
    if region and region != _DEFAULT_REGION:
        settings["CreateBucketConfiguration"] = {"LocationConstraint": region}
    try:
        client.create_bucket(Bucket=bucket, **settings)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if code in _BUCKET_PRESENT:
            return False
        raise _refusal(error) from None
    except BotoCoreError:
        raise BootstrapError(OBJECT_STORE_UNAVAILABLE) from None
    return True


def _write_if_absent(objects: Any, bucket: str, key: str) -> bool:
    """Write one empty object create-only. Return False when the store refuses it as present."""
    try:
        objects.put(bucket=bucket, key=key, data=b"", if_absent=True)
    except DuplicateArtifactError:
        return False
    except ClientError as error:
        raise _refusal(error) from None
    except BotoCoreError:
        raise BootstrapError(OBJECT_STORE_UNAVAILABLE) from None
    return True


def check_create_only(objects: Any, bucket: str, prefix: str) -> None:
    """Check that the store accepts a first create-only write of one key, refuses a second, and leave no object.

    Sync's artifact store writes some objects only when the key is absent, and relies on the
    store refusing the second write. A store that accepts it would let a write replace a
    stored artifact. The key is new, so a store that refuses the first write refuses every
    create-only write, and no artifact could be stored.

    Sync also deletes objects it no longer needs, so a store that refuses to delete the check
    key stops bootstrap too, unless an earlier refusal already did.
    """
    path = f"{CREATE_ONLY_CHECK_PATH}/{uuid.uuid4()}"
    key = f"{prefix}/{path}" if prefix else path
    try:
        unsupported = not _write_if_absent(objects, bucket, key) or _write_if_absent(objects, bucket, key)
    except BootstrapError:
        _delete_check_key(objects, bucket, key)
        raise
    refusal = _delete_check_key(objects, bucket, key)
    if unsupported:
        raise BootstrapError(OBJECT_STORE_UNSUPPORTED)
    if refusal is not None:
        raise refusal


def _delete_check_key(objects: Any, bucket: str, key: str) -> BootstrapError | None:
    """Delete the check key, and return the refusal when the store does not delete it."""
    try:
        objects.delete(bucket=bucket, key=key)
    except ClientError as error:
        logger.error("the create-only check could not delete its key under %s", CREATE_ONLY_CHECK_PATH)  # noqa: TRY400 - a fixed message; the family follows.
        return _refusal(error)
    except BotoCoreError:
        logger.error("the create-only check could not delete its key under %s", CREATE_ONLY_CHECK_PATH)  # noqa: TRY400 - a fixed message; the family follows.
        return BootstrapError(OBJECT_STORE_UNAVAILABLE)
    return None


async def converge_work_pool(client: Any, name: str) -> bool:
    """Create the process work pool when it is absent, and refuse another type.

    Read first. Creating unconditionally and treating a conflict as success would
    accept a pool of some other type that happens to carry this name, and the
    worker would then fail to join it long after bootstrap reported success.
    """
    try:
        existing = await client.read_work_pool(name)
    except ObjectNotFound:
        existing = None
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(WORK_POOL_UNAVAILABLE) from None
    if existing is not None:
        if existing.type != PROCESS_POOL_TYPE:
            raise BootstrapError(WORK_POOL_CONFLICT)
        return False
    try:
        await client.create_work_pool(
            WorkPoolCreate(
                name=name,
                type=PROCESS_POOL_TYPE,
                base_job_template=ProcessWorker.get_default_base_job_template(),
            )
        )
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(WORK_POOL_UNAVAILABLE) from None
    return True


def _required(name: str) -> str:
    """Return one required setting's value, refusing absence without echoing it."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        logger.error("bootstrap setting %s is missing", name)
        raise BootstrapError(SETTING_MISSING)
    return value


async def _converge_pool(*names: str) -> bool:
    """Create each work pool that is absent, with one Prefect client; return whether one was created.

    The one name is the service work pool; the build work pool is removed (spec 031, T247).

    Raises:
        TimeoutError: when the step reaches its limit; its client is then closed.
    """

    async def converge() -> bool:
        created = False
        async with get_client() as client:
            for name in names:
                created = await converge_work_pool(client, name) or created
        return created

    return await asyncio.wait_for(converge(), WORK_POOL_LIMIT)


async def _create_scheduled_runs() -> None:
    """Own one Prefect client for the request to create the scheduled runs of the deployment.

    Raises:
        TimeoutError: when the request reaches its limit; its client is then closed.
    """

    async def request() -> None:
        async with get_client() as client:
            await PrefectOrchestration(client).create_scheduled_runs()

    await asyncio.wait_for(request(), SCHEDULED_RUNS_LIMIT)


async def _match_schedules(projection: ProductProjection) -> None:
    """Own one Prefect client for the step that gives the deployment its schedules again."""
    async with get_client() as client:
        await match_prefect_schedules(projection, PrefectOrchestration(client))


def _limited_session() -> boto3.Session:
    """Return a session that only the setup uses, and whose clients all have the limits of the setup.

    The limits are the default of the session and not an argument of the S3 client, because botocore
    makes another client of this session when it requests the temporary keys of a role.
    """
    session = botocore.session.get_session()
    session.set_default_client_config(
        Config(
            connect_timeout=OBJECT_STORE_CONNECT_LIMIT,
            read_timeout=OBJECT_STORE_READ_LIMIT,
            retries={"total_max_attempts": OBJECT_STORE_ATTEMPTS},
        )
    )
    return boto3.Session(botocore_session=session)


def _s3_client(arguments: dict[str, Any]) -> Any:
    """Build the S3 client of the setup from checked arguments, naming only the setting botocore refuses.

    botocore's own refusals quote the value they refuse ("Invalid endpoint: <url>"), so
    none of their text is logged: only a fixed line and the family.
    """
    try:
        # The session is made here too: an AWS_PROFILE that does not exist is refused by it, not by the client.
        return _limited_session().client("s3", **arguments)
    except InvalidRegionError:
        logger.error("the S3 client refused %s", S3_REGION_ENV)  # noqa: TRY400 - botocore's text quotes the value.
        raise BootstrapError(OBJECT_STORE_SETTING_INVALID) from None
    except BotoCoreError as error:
        # Another client setting, such as a partial key pair or an absent AWS_PROFILE: the
        # class names the cause, and its text, which may quote a value, is not logged.
        logger.error("the S3 client refused its settings (%s)", type(error).__name__)  # noqa: TRY400 - see above.
        raise BootstrapError(OBJECT_STORE_SETTING_INVALID) from None
    except ValueError:
        logger.error("the S3 client refused %s", S3_ENDPOINT_ENV)  # noqa: TRY400 - botocore's text quotes the value.
        raise BootstrapError(OBJECT_STORE_ENDPOINT_INVALID) from None
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(OBJECT_STORE_UNAVAILABLE) from None


def _restore_schedules(projection: ProductProjection) -> None:
    """Create the Prefect schedule of every stored schedule again, or fail the bootstrap.

    Applying the deployment sends an empty list of schedules. Prefect keeps the schedules when each
    of them has a slug, and removes them all when one has none, for example a schedule added in the
    Prefect interface. This step creates again what is missing, so a schedule keeps starting runs
    after a bootstrap (spec 021, research R13).

    Raises:
        BootstrapError: ``schedules-not-matched`` when the store or the task manager fails.
    """
    try:
        asyncio.run(_match_schedules(projection))
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Only the class name: the text of a provider error can hold an address or a credential.
        logger.error("%s: %s", SCHEDULES_NOT_MATCHED, type(error).__name__)  # noqa: TRY400 - the class only.
        raise BootstrapError(SCHEDULES_NOT_MATCHED) from None


def _request_scheduled_runs() -> None:
    """Ask Prefect to create the scheduled runs that the apply deleted, and log a failure without raising it.

    Prefect creates them itself a few seconds later, so a failure does not end the setup (spec 041, FR-014).
    """
    try:
        asyncio.run(_create_scheduled_runs())
    except TimeoutError:
        logger.warning(
            "the request to create the scheduled runs did not end within its limit of %g s; "
            "the task manager creates them itself",
            SCHEDULED_RUNS_LIMIT,
        )
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Only the class name: the text of a provider error can hold an address or a credential.
        logger.warning(
            "the request to create the scheduled runs failed (%s); the task manager creates them itself",
            getattr(error, "error_class", None) or type(error).__name__,
        )
    else:
        logger.info("scheduled runs requested from the task manager")


def _drop_traceback(record: logging.LogRecord) -> bool:
    """Keep a log line, and remove the traceback of its error."""
    record.exc_info = None
    return True


@contextlib.contextmanager
def _no_botocore_traceback() -> Iterator[None]:
    """Remove the traceback from the line that botocore logs when it gets no temporary keys.

    The text of that error holds the address of the sign-in server. The filter is removed again,
    because the logger also serves the clients of the runs.
    """
    source = logging.getLogger("botocore.credentials")
    source.addFilter(_drop_traceback)
    try:
        yield
    finally:
        source.removeFilter(_drop_traceback)


def _object_store_step(client: Any, bucket: str, region: str | None, prefix: str) -> None:
    """Create the bucket when it is absent, and check that the store keeps what Sync writes."""
    with _no_botocore_traceback():
        created = converge_bucket(client, bucket, region)
        logger.info("bucket %s", "created" if created else "present")
        check_create_only(Boto3S3Client(client), bucket, prefix)
    logger.info("object store refuses a second create-only write")


def _work_pool_step(work_pool: str) -> None:
    """Create the work pool when it is absent, within the limit of the step."""
    try:
        created = asyncio.run(_converge_pool(work_pool))
    except BootstrapError:
        raise
    except TimeoutError:
        logger.error("the work pool step did not end within its limit of %g s", WORK_POOL_LIMIT)  # noqa: TRY400 - a fixed message; the family follows.
        raise BootstrapError(WORK_POOL_UNAVAILABLE) from None
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(WORK_POOL_UNAVAILABLE) from None
    logger.info("work pool %s", "created" if created else "present")


def _product_schema_step() -> ProductProjection:
    """Converge the product schema, which building the projection does, and return the projection."""
    try:
        projection = service_product_projection()
    except (EarlierProductDatabaseError, DuplicateConfigurationNamesError) as error:
        # The message names the tables and their missing columns, or the configuration names
        # and IDs that an earlier build let several configurations share, never another value
        # of the database, and says what to do.
        logger.error("%s", error)  # noqa: TRY400 - a fixed message; the family follows.
        raise BootstrapError(PRODUCT_DATABASE_FROM_EARLIER_BUILD) from None
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(PRODUCT_STORE_UNAVAILABLE) from None
    logger.info("product schema converged; the configuration registry is the operator's to fill")
    return projection


def _deployment_step() -> None:
    """Apply the service deployment and its pull steps, within the limit of the step."""
    try:
        result = apply_deployment(time_limit=DEPLOYMENT_LIMIT)
    except TimeoutError:
        logger.error("the deployment step did not end within its limit of %g s", DEPLOYMENT_LIMIT)  # noqa: TRY400 - a fixed message; the family follows.
        raise BootstrapError(DEPLOYMENT_FAILED) from None
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(DEPLOYMENT_FAILED) from None
    if result != 0:
        raise BootstrapError(DEPLOYMENT_FAILED)
    logger.info("deployment applied")


def _converge() -> None:
    """Run every convergence step in the order a deployment depends on; each logs its line when it ends.

    The apply comes after the product schema, because it deletes the scheduled runs of the
    deployment: a failure that can come before it does (spec 041, research R14).

    Synchronous on purpose. Several of these steps own an event loop of their own --
    the Prefect steps here, and the installed deployment's own entry point --
    and a loop already running here would leave them unable to start one.
    """
    try:
        arguments = s3_client_arguments(os.environ)
        prefix = s3_key_prefix(os.environ)
    except EndpointSettingError as error:
        # The message names the setting and the rule, never the value (`storage._endpoint`).
        logger.error("%s", error)  # noqa: TRY400 - a fixed message; the family follows.
        raise BootstrapError(OBJECT_STORE_ENDPOINT_INVALID) from None
    except ValueError as error:
        # Storage's own checks: the message names the setting, never its value.
        logger.error("%s", error)  # noqa: TRY400 - a fixed message; the family follows.
        raise BootstrapError(OBJECT_STORE_SETTING_INVALID) from None
    client = _s3_client(arguments)
    check_store_settings(arguments["endpoint_url"])
    _object_store_step(client, _required(S3_BUCKET_ENV), arguments["region_name"], prefix)
    work_pool = _required(WORK_POOL_ENV)
    _work_pool_step(work_pool)
    projection = _product_schema_step()
    _deployment_step()
    _request_scheduled_runs()

    _restore_schedules(projection)
    logger.info("schedules handed to the task manager")

    # Last, so a record exists only once every step above has completed. The Sync API and the
    # worker refuse to start until it names their own version and work pool (spec 018 FR-007b).
    try:
        record = projection.write_bootstrap_record(installed_server_version(), work_pool)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise BootstrapError(BOOTSTRAP_RECORD_FAILED) from None
    logger.info("bootstrap recorded for Sync version %s and work pool %s", record.sync_version, record.work_pool)


def _configure_logging() -> None:
    """Report this job's progress lines at INFO.

    Importing Prefect configures the root logger before `main` runs, so `basicConfig` does
    nothing, and this logger inherits a level that drops every INFO line: the job would
    report only its refusals. The package logger's level is set instead; the root handlers
    print it.
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | infrahub-sync bootstrap | %(message)s")
    configure_service_logging()


def main() -> int:
    """Converge this deployment's durable objects, reporting only a family on failure."""
    _configure_logging()
    try:
        install_custom_ca_bundle()
    except TrustStoreError as error:
        logger.error("%s", error)  # noqa: TRY400 - the message names a file, never its content.
        return 1
    try:
        _converge()
    except BootstrapError as error:
        logger.error("refused: %s", error.family)  # noqa: TRY400 - the family is the whole report.
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
