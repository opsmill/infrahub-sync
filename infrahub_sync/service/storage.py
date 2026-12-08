"""Service-only adapters for PostgreSQL records and S3-compatible artifacts."""

from __future__ import annotations

import contextlib
import os
from typing import TYPE_CHECKING, Any

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import ClientError
from psycopg import conninfo
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from infrahub_sync.product_store import (
    DuplicateArtifactError,
    ProductProjection,
    ProductStoreProviderError,
    production_product_projection,
)
from infrahub_sync.service.apply_guard import connect_guard_session, dsn_secret_values

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_CONDITIONAL_CONFLICT_ATTEMPTS = 3
DATABASE_URL_ENV = "INFRAHUB_SYNC_DATABASE_URL"
S3_BUCKET_ENV = "INFRAHUB_SYNC_S3_BUCKET"
S3_PREFIX_ENV = "INFRAHUB_SYNC_S3_PREFIX"
S3_ENDPOINT_ENV = "INFRAHUB_SYNC_S3_ENDPOINT_URL"
S3_REGION_ENV = "INFRAHUB_SYNC_S3_REGION"
S3_ADDRESSING_STYLE_ENV = "INFRAHUB_SYNC_S3_ADDRESSING_STYLE"
# `path` is what botocore uses with an endpoint URL unless told otherwise, and what the
# bundled store answers; `virtual` puts the bucket in the host name.
S3_ADDRESSING_STYLES = frozenset({"path", "virtual"})
DEFAULT_S3_ADDRESSING_STYLE = "path"
# With no endpoint URL the client reaches AWS S3, and botocore chooses the style itself, as
# it did before the addressing style was a setting: forcing `path` there would change it.
_SDK_ADDRESSING_STYLE = "auto"
DEFAULT_S3_PREFIX = "infrahub-sync"
_ENDPOINT_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


class ServiceStorageStartupError(RuntimeError):
    """Service durable storage could not initialize at process construction."""

    def __init__(self) -> None:
        super().__init__("service durable storage startup failed")


class S3ProtocolError(RuntimeError):
    """An S3 SDK response does not satisfy the product-store byte contract."""

    def __init__(self) -> None:
        super().__init__("S3 get response body must return bytes")


class PsycopgConnectionFactory:
    """Convert Psycopg connection failures to the driver-neutral provider error."""

    def __init__(self, connector: Callable[[str], Any] = psycopg.connect) -> None:
        self._connector = connector

    def __call__(self, database_url: str) -> Any:
        try:
            return _PsycopgConnection(self._connector(database_url))
        except psycopg.Error as error:
            raise _provider_error(error) from None


def _provider_error(error: psycopg.Error) -> ProductStoreProviderError:
    """Discard driver details while retaining the documented SQLSTATE discriminator."""
    sqlstate = error.sqlstate if isinstance(error.sqlstate, str) else None
    return ProductStoreProviderError(sqlstate=sqlstate)


class _PsycopgCursor:
    """DB-API cursor boundary that marks only Psycopg failures."""

    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    def execute(self, statement: str, parameters: Any = None) -> Any:
        try:
            if parameters is None:
                return self._cursor.execute(statement)
            return self._cursor.execute(statement, parameters)
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def fetchone(self) -> Any:
        try:
            return self._cursor.fetchone()
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def fetchall(self) -> Any:
        try:
            return self._cursor.fetchall()
        except psycopg.Error as error:
            raise _provider_error(error) from None

    @property
    def rowcount(self) -> int:
        try:
            return self._cursor.rowcount
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def close(self) -> None:
        try:
            self._cursor.close()
        except psycopg.Error as error:
            raise _provider_error(error) from None


class _PsycopgConnection:
    """DB-API connection boundary that marks only Psycopg failures."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def cursor(self) -> _PsycopgCursor:
        try:
            return _PsycopgCursor(self._connection.cursor())
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def commit(self) -> None:
        try:
            self._connection.commit()
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def rollback(self) -> None:
        try:
            self._connection.rollback()
        except psycopg.Error as error:
            raise _provider_error(error) from None

    def close(self) -> None:
        try:
            self._connection.close()
        except psycopg.Error as error:
            raise _provider_error(error) from None


def _required_setting(values: Mapping[str, str], name: str) -> str:
    """Return a non-empty setting without reflecting its value."""
    value = values.get(name)
    if value is None or not value.strip():
        msg = f"{name} must be set"
        raise ValueError(msg)
    return value


def _optional_setting(values: Mapping[str, str], name: str) -> str | None:
    """Return one optional non-empty setting without reflecting its value."""
    value = values.get(name)
    if value is None:
        return None
    if not value.strip():
        msg = f"{name} must be a non-empty string when set"
        raise ValueError(msg)
    return value


def _database_url(values: Mapping[str, str]) -> str:
    """Return one non-empty connection string accepted by Psycopg's conninfo parser."""
    database_url = _required_setting(values, DATABASE_URL_ENV)
    try:
        conninfo.conninfo_to_dict(database_url)
    except psycopg.ProgrammingError:
        msg = f"{DATABASE_URL_ENV} must be a PostgreSQL connection string"
        raise ValueError(msg) from None
    return database_url


def service_database_url(values: Mapping[str, str]) -> str:
    """Return the product database setting of the service, checked as a PostgreSQL connection string.

    The pre-heat of a sync worker opens its listening connection with it (spec 031, T254).

    Raises:
        ValueError: the setting is missing or is not a connection string; the message names the
            setting, never its value.
    """
    return _database_url(values)


def service_guard_session(*, environ: Mapping[str, str] | None = None) -> psycopg.Connection[Any]:
    """Open the configuration write guard's own direct PostgreSQL session.

    The guard holds a session-level advisory lock across a whole write, so it needs a
    dedicated direct session rather than a product-store connection. It reuses the one
    service database setting: there is no separate guard connection string, and this
    session is never handed to an adapter or to the product store.
    """
    values: Mapping[str, str] = os.environ if environ is None else environ
    return connect_guard_session(_database_url(values))


def service_guard_secrets(*, environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Return the redaction values the service database setting itself carries.

    A keyword connection string is not URL-shaped, so the environment collector cannot see
    its password; without this, a driver message could carry it out through a guard
    failure's cause chain.
    """
    values: Mapping[str, str] = os.environ if environ is None else environ
    return dsn_secret_values(_database_url(values))


def service_database_connection(values: Mapping[str, str]) -> Any:
    """Open one plain product-database connection, with no schema initialization.

    The start check reads the bootstrap record on it before anything else touches the
    database (`start_check.py`).

    Raises:
        ValueError: when the database setting is missing or is not a connection string; the
            message names the setting, never its value.
        ProductStoreProviderError: when the database cannot be reached; it carries no driver text.
    """
    return PsycopgConnectionFactory()(_database_url(values))


class EndpointSettingError(ValueError):
    """The S3 endpoint setting is refused; the message names the setting, never its value."""


def _endpoint(values: Mapping[str, str]) -> str | None:
    """Validate the optional S3-compatible endpoint, passing the operator string to Boto3."""
    try:
        endpoint = _optional_setting(values, S3_ENDPOINT_ENV)
    except ValueError as error:
        raise EndpointSettingError(str(error)) from None
    if endpoint is None:
        return None
    msg = f"{S3_ENDPOINT_ENV} must be an absolute http or https URL without userinfo"
    try:
        parsed = _ENDPOINT_URL_ADAPTER.validate_python(endpoint)
    except ValidationError:
        raise EndpointSettingError(msg) from None
    if parsed.username is not None or parsed.password is not None:
        raise EndpointSettingError(msg)
    return endpoint


def _addressing_style(values: Mapping[str, str], *, endpoint: str | None) -> str:
    """Return the configured S3 addressing style; an unknown value is refused without its value."""
    style = _optional_setting(values, S3_ADDRESSING_STYLE_ENV)
    if style is None:
        return DEFAULT_S3_ADDRESSING_STYLE if endpoint is not None else _SDK_ADDRESSING_STYLE
    if style not in S3_ADDRESSING_STYLES:
        msg = f"{S3_ADDRESSING_STYLE_ENV} must be path or virtual"
        raise ValueError(msg)
    return style


def s3_client_arguments(values: Mapping[str, str]) -> dict[str, Any]:
    """Validate the S3 settings and return the keyword arguments of `boto3.client("s3", ...)`.

    The Sync API, the worker and bootstrap all build their client from these. Every check runs
    before any client exists, so a refused endpoint, region or addressing style never reaches
    the SDK, and no refusal reflects the setting's value.
    """
    endpoint = _endpoint(values)
    region = _optional_setting(values, S3_REGION_ENV)
    return {
        "endpoint_url": endpoint,
        "region_name": region,
        "config": Config(s3={"addressing_style": _addressing_style(values, endpoint=endpoint)}),
    }


def s3_key_prefix(values: Mapping[str, str]) -> str:
    """Return the object-key prefix without surrounding slashes; unset means `infrahub-sync`."""
    return (_optional_setting(values, S3_PREFIX_ENV) or DEFAULT_S3_PREFIX).strip("/")


def service_product_projection(
    *,
    environ: Mapping[str, str] | None = None,
    database_connect: Callable[[], Any] | None = None,
    s3_client_builder: Callable[..., Any] = boto3.client,
    projection_builder: Callable[..., ProductProjection] = production_product_projection,
) -> ProductProjection:
    """Build the one PostgreSQL/S3 projection used by a service process."""
    values: Mapping[str, str] = os.environ if environ is None else environ
    database_url = _database_url(values)
    bucket = _required_setting(values, S3_BUCKET_ENV)
    prefix = s3_key_prefix(values)
    arguments = s3_client_arguments(values)
    connect = database_connect or (lambda: PsycopgConnectionFactory()(database_url))
    try:
        client = Boto3S3Client(s3_client_builder("s3", **arguments))
    except Exception:  # noqa: BLE001  # SDK construction is one fixed startup boundary.
        raise ServiceStorageStartupError from None
    try:
        return projection_builder(connect=connect, s3_client=client, bucket=bucket, prefix=prefix)
    except ProductStoreProviderError:
        raise ServiceStorageStartupError from None


def _error_code(error: ClientError) -> str | None:
    """Return the SDK service code without reading an error message."""
    value = error.response.get("Error", {}).get("Code")
    return value if isinstance(value, str) else None


def _http_status(error: ClientError) -> int | None:
    """Return the exact SDK response status without coercion."""
    value = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return value if type(value) is int else None  # pylint: disable=unidiomatic-typecheck  # Exact response boundary.


class Boto3S3Client:
    """Adapt Boto3's low-level client to the product-store S3 protocol."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def put(self, *, bucket: str, key: str, data: bytes, if_absent: bool = False) -> None:
        """Write one byte object, preserving the create-only remote precondition."""
        arguments: dict[str, object] = {"Bucket": bucket, "Key": key, "Body": data}
        if not if_absent:
            self._client.put_object(**arguments)
            return
        arguments["IfNoneMatch"] = "*"
        for attempt in range(_CONDITIONAL_CONFLICT_ATTEMPTS):
            try:
                self._client.put_object(**arguments)
            except ClientError as error:
                response = _error_code(error), _http_status(error)
                if response == ("PreconditionFailed", 412):
                    msg = "S3 object already exists"
                    raise DuplicateArtifactError(msg) from None
                if response == ("ConditionalRequestConflict", 409) and attempt + 1 < _CONDITIONAL_CONFLICT_ATTEMPTS:
                    continue
                raise
            return

    def get(self, *, bucket: str, key: str) -> bytes | None:
        """Return exact object bytes, mapping only the exact missing-object response."""
        try:
            response = self._client.get_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if (_error_code(error), _http_status(error)) == ("NoSuchKey", 404):
                return None
            raise
        try:
            with contextlib.closing(response["Body"]) as body:
                result = body.read()
        except (AttributeError, KeyError, TypeError):
            raise S3ProtocolError from None
        if type(result) is not bytes:  # pylint: disable=unidiomatic-typecheck  # Exact protocol contract.
            raise S3ProtocolError
        return result

    def head(self, *, bucket: str, key: str) -> int | None:
        """Return the stored object's exact length, mapping only the missing-object response."""
        try:
            response = self._client.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if (_error_code(error), _http_status(error)) in {("NoSuchKey", 404), ("404", 404)}:
                return None
            raise
        length = response.get("ContentLength")
        if type(length) is not int:  # pylint: disable=unidiomatic-typecheck  # Exact protocol contract.
            raise S3ProtocolError
        return length

    def get_bounded(self, *, bucket: str, key: str, limit: int) -> bytes | None:
        """Read at most one byte past the bound, so an overrun is detectable unbuffered."""
        try:
            response = self._client.get_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if (_error_code(error), _http_status(error)) == ("NoSuchKey", 404):
                return None
            raise
        try:
            with contextlib.closing(response["Body"]) as body:
                result = body.read(limit + 1)
        except (AttributeError, KeyError, TypeError):
            raise S3ProtocolError from None
        if type(result) is not bytes:  # pylint: disable=unidiomatic-typecheck  # Exact protocol contract.
            raise S3ProtocolError
        return result

    def copy(self, *, bucket: str, source: str, destination: str) -> None:
        """Copy exactly one object within the configured bucket."""
        self._client.copy_object(Bucket=bucket, Key=destination, CopySource={"Bucket": bucket, "Key": source})

    def delete(self, *, bucket: str, key: str) -> None:
        """Delete exactly one object key."""
        self._client.delete_object(Bucket=bucket, Key=key)
