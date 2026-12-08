"""Service-wide settings of the Sync API that admission reads per request.

``INFRAHUB_SYNC_REQUIRE_APPROVAL`` makes ``apply`` refuse a run without a matching approval and
makes ``sync`` refuse to start. It is read again for every request, so a restart with a new value
takes effect without touching stored runs, and it is validated once when the application is created,
so a malformed value stops the service instead of silently meaning "off".

``INFRAHUB_SYNC_WEB_DIRECTORY`` names the directory of the built web interface. It is read once,
when the service application is built, and never stops the service: a value that names no usable
directory is logged and treated as unset.

``INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`` and ``INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`` define the
``admin`` account. They are read once, when the served application is built, and a value that is
not accepted stops the service. ``INFRAHUB_SYNC_SESSION_IDLE_SECONDS`` is the period without
activity after which a session ends. ``INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT`` is the time limit of
each health check and ``INFRAHUB_SYNC_HEALTH_MIN_WORKERS`` the number of live workers below which the
health report is unhealthy.

``INFRAHUB_SYNC_ENCRYPTION_KEY`` and ``INFRAHUB_SYNC_WORKER_TOKEN`` are read by ``sync-api``: the key
of stored credentials and the token of the ``worker`` account. Both are required: a ``sync-api``
process refuses to start without either, or with a value that is not accepted.
``INFRAHUB_SYNC_WORKER_TOKEN`` and ``INFRAHUB_SYNC_API_URL`` are read by each ``sync-worker`` to
reach the Sync API, when a run names a stored credential: a worker without either starts, and each
such run fails before it reads the source, with a cause that names both variables. No message of this
module contains a value.

``INFRAHUB_SYNC_AUTOMATIC_RESUME`` makes the Sync service resume an interrupted ``apply`` without a
person. It is off unless set, it is read again each time an ``apply`` is found interrupted, and it
is validated once when the application is created, like ``INFRAHUB_SYNC_REQUIRE_APPROVAL``.

``INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`` and ``INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS`` are the limits
that the directory of an installed version applies: a size once unpacked and a number of files. The
limit on the size of one adapter file is removed with the build of adapter files on a worker, its last
reader (spec 031, T247). ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`` is the absolute path of the
directory where a ``sync-worker`` keeps the directory of each installed version that its runs load;
unset means the scratch directory of the stage. The cache of adapter files on a worker and the
setting of its limit are removed with the adapter file (spec 031, T222).

``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`` is the limit on one source archive.

The settings of the build worker are removed with it (spec 031, T247): the time limit of a build job,
the work pool of build jobs and the package indexes of the build worker. No process reads them, so
a value left in an environment changes nothing.
"""

from __future__ import annotations

import base64
import netrc
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import structlog

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.build_network import (
    PUBLIC_PACKAGE_INDEX,
    index_address_key,
    index_address_refusal,
    proxy_environment,
    proxy_secret_values,
)
from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting

from .credentials import TOKEN_PREFIXES, is_encodable

if TYPE_CHECKING:
    from collections.abc import Mapping

REQUIRE_APPROVAL_ENV = "INFRAHUB_SYNC_REQUIRE_APPROVAL"
AUTOMATIC_RESUME_ENV = "INFRAHUB_SYNC_AUTOMATIC_RESUME"
WEB_DIRECTORY_ENV = "INFRAHUB_SYNC_WEB_DIRECTORY"
ADMIN_ACCOUNT_PASSWORD_ENV = "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD"
ADMIN_ACCOUNT_TOKEN_ENV = "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"
SESSION_IDLE_SECONDS_ENV = "INFRAHUB_SYNC_SESSION_IDLE_SECONDS"
ENCRYPTION_KEY_ENV = "INFRAHUB_SYNC_ENCRYPTION_KEY"
WORKER_TOKEN_ENV = "INFRAHUB_SYNC_WORKER_TOKEN"
WORKER_API_URL_ENV = "INFRAHUB_SYNC_API_URL"
ENCRYPTION_KEY_BYTES = 32
HEALTH_CHECK_TIMEOUT_ENV = "INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT"
HEALTH_MIN_WORKERS_ENV = "INFRAHUB_SYNC_HEALTH_MIN_WORKERS"
ADAPTER_UNPACKED_MAX_BYTES_ENV = "INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES"
ADAPTER_MAX_MEMBERS_ENV = "INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS"
ADAPTER_UNPACK_DIR_ENV = "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"
ADAPTER_SOURCE_MAX_BYTES_ENV = "INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES"
# The package index settings of each sync worker and of the Sync API (spec 031, T228, FR-066, FR-068).
RUNTIME_INDEX_URL_ENV = "INFRAHUB_SYNC_RUNTIME_INDEX_URL"
RUNTIME_EXTRA_INDEX_URLS_ENV = "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS"
RUNTIME_NETRC_FILE_ENV = "INFRAHUB_SYNC_RUNTIME_NETRC_FILE"

PASSWORD_MIN_LENGTH = 12
# The longest password that is checked or stored. A longer one is refused before any hash is
# computed, so the size of a request cannot set the cost of a password check.
PASSWORD_MAX_LENGTH = 1024
ADMIN_ACCOUNT_TOKEN_MIN_LENGTH = 16
SESSION_IDLE_SECONDS_DEFAULT = 28800
SESSION_IDLE_SECONDS_MINIMUM = 60
# The largest period that a ``timedelta`` holds with room to spare: about 31,700 years.
SESSION_IDLE_SECONDS_MAXIMUM = 999_999_999_999
_SESSION_IDLE_SECONDS_MAX_DIGITS = len(str(SESSION_IDLE_SECONDS_MAXIMUM))
_SESSION_IDLE_SECONDS_RULE = (
    f"must be a whole number from {SESSION_IDLE_SECONDS_MINIMUM} to {SESSION_IDLE_SECONDS_MAXIMUM}"
)

HEALTH_CHECK_TIMEOUT_DEFAULT = 3
HEALTH_CHECK_TIMEOUT_MINIMUM = 1
HEALTH_CHECK_TIMEOUT_MAXIMUM = 60
HEALTH_MIN_WORKERS_DEFAULT = 1
HEALTH_MIN_WORKERS_MINIMUM = 1
# More than any sensible number of workers. The cap also keeps the text short: Python refuses to
# convert a very long text of digits.
HEALTH_MIN_WORKERS_MAXIMUM = 999_999_999
_HEALTH_MIN_WORKERS_MAX_DIGITS = len(str(HEALTH_MIN_WORKERS_MAXIMUM))

_MEBIBYTE = 1024 * 1024
# The base package holds the defaults of the two limits.
ADAPTER_UNPACKED_MAX_BYTES_DEFAULT = DEFAULT_ARCHIVE_LIMITS.max_unpacked_bytes
ADAPTER_MAX_MEMBERS_DEFAULT = DEFAULT_ARCHIVE_LIMITS.max_members
ADAPTER_SOURCE_MAX_BYTES_DEFAULT = 16 * _MEBIBYTE
# The largest accepted limit, for a size in bytes (about 931 GiB) and for a number of members. The
# cap also keeps the text short: Python refuses to convert a very long text of digits.
ADAPTER_LIMIT_MAXIMUM = 999_999_999_999
_ADAPTER_LIMIT_MAX_DIGITS = len(str(ADAPTER_LIMIT_MAXIMUM))

logger = structlog.get_logger(__name__)

_TRUE_VALUES = frozenset({"true", "1", "yes", "on"})
_FALSE_VALUES = frozenset({"false", "0", "no", "off"})


def _parse_flag(name: str, value: str | None) -> bool:
    """Return the boolean a flag variable names; unset means off.

    Raises:
        ValueError: The value is not one of the accepted words; the message names the variable
            and the accepted values, never the value itself.
    """
    if value is None:
        return False
    normalized = value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    msg = f"{name} must be one of true, 1, yes, on, false, 0, no or off (in any case)"
    raise ValueError(msg)


def approval_required() -> bool:
    """Return whether this site requires an approved plan before ``apply`` and refuses ``sync``.

    Raises:
        ValueError: ``INFRAHUB_SYNC_REQUIRE_APPROVAL`` holds a value that is not accepted.
    """
    return _parse_flag(REQUIRE_APPROVAL_ENV, os.environ.get(REQUIRE_APPROVAL_ENV))


def automatic_resume_enabled() -> bool:
    """Return whether this site resumes an interrupted ``apply`` without a person.

    Raises:
        ValueError: ``INFRAHUB_SYNC_AUTOMATIC_RESUME`` holds a value that is not accepted.
    """
    return _parse_flag(AUTOMATIC_RESUME_ENV, os.environ.get(AUTOMATIC_RESUME_ENV))


def web_directory() -> Path | None:
    """Return the resolved directory of the built web interface, or ``None`` when there is none.

    Unset or empty means no web interface. A value whose resolved directory holds no regular file
    ``index.html``, or that cannot be checked, is logged as a warning and treated as unset, so it
    never stops the service.
    """
    value = os.environ.get(WEB_DIRECTORY_ENV, "").strip()
    if not value:
        return None
    try:
        directory = Path(value).resolve()
        found = (directory / "index.html").is_file()
    except (OSError, RuntimeError) as error:
        # `is_file` raises PermissionError for a directory the service cannot enter, and `resolve`
        # raises RuntimeError for a symbolic link loop before Python 3.13. Never the error text.
        logger.warning(
            "web interface directory cannot be checked; the web interface is not served",
            variable=WEB_DIRECTORY_ENV,
            error_type=type(error).__name__,
        )
        return None
    if not found:
        logger.warning(
            "web interface directory holds no index.html; the web interface is not served",
            variable=WEB_DIRECTORY_ENV,
            path=str(directory),
        )
        return None
    return directory


class AccountSettingsError(ValueError):
    """A variable that defines accounts or sessions holds a value that is not accepted.

    The message names the variable and the rule, never the value.
    """


@dataclass(frozen=True)
class AdminAccountSettings:
    """The password and the optional API token of the ``admin`` account, as the environment gives them."""

    password: str = field(repr=False)
    token: str | None = field(default=None, repr=False)


def admin_account_settings(environ: Mapping[str, str] | None = None) -> AdminAccountSettings:
    """Return the validated variables of the ``admin`` account.

    An empty token counts as unset: ``admin`` then has no API token.

    Raises:
        AccountSettingsError: the password is unset, empty, shorter than 12 or longer than 1,024
            characters, or not valid UTF-8 text; or the token is shorter than 16 characters,
            holds a character that is not printable ASCII, starts or ends with a space, or
            starts with ``ifs_pat_`` or ``ifs_ses_``.
    """
    env = os.environ if environ is None else environ
    password = env.get(ADMIN_ACCOUNT_PASSWORD_ENV, "")
    if not password:
        msg = f"{ADMIN_ACCOUNT_PASSWORD_ENV} must be set: it is the password of the admin account"
        raise AccountSettingsError(msg)
    if len(password) < PASSWORD_MIN_LENGTH:
        msg = f"{ADMIN_ACCOUNT_PASSWORD_ENV} must have at least {PASSWORD_MIN_LENGTH} characters"
        raise AccountSettingsError(msg)
    if len(password) > PASSWORD_MAX_LENGTH:
        # No sign-in could succeed with it: a sign-in refuses a longer password before any check.
        msg = f"{ADMIN_ACCOUNT_PASSWORD_ENV} must have at most {PASSWORD_MAX_LENGTH} characters"
        raise AccountSettingsError(msg)
    if not is_encodable(password):
        # A byte that is not UTF-8 reaches Python as a lone surrogate, which cannot be hashed.
        msg = f"{ADMIN_ACCOUNT_PASSWORD_ENV} must be valid UTF-8 text"
        raise AccountSettingsError(msg)
    token = env.get(ADMIN_ACCOUNT_TOKEN_ENV, "")
    if not token:
        return AdminAccountSettings(password=password)
    _check_environment_token(ADMIN_ACCOUNT_TOKEN_ENV, token, AccountSettingsError)
    return AdminAccountSettings(password=password, token=token)


def _check_environment_token(name: str, token: str, error: type[AccountSettingsError]) -> None:
    """Refuse a token that the environment defines and that a request could never present.

    Raises:
        AccountSettingsError: of the given class; the message names the variable and the rule.
    """
    if len(token) < ADMIN_ACCOUNT_TOKEN_MIN_LENGTH:
        msg = f"{name} must have at least {ADMIN_ACCOUNT_TOKEN_MIN_LENGTH} characters"
        raise error(msg)
    if not (token.isascii() and token.isprintable()) or token != token.strip():
        # A request presents the token in an HTTP header, which the Sync API reads as Latin-1 and
        # without surrounding spaces: any other token could never match. A byte that is not UTF-8
        # reaches Python as a lone surrogate, which has no digest.
        msg = f"{name} must hold printable ASCII characters only, with no space at either end"
        raise error(msg)
    if token.startswith(TOKEN_PREFIXES):
        msg = f"{name} must not start with {' or '.join(TOKEN_PREFIXES)}"
        raise error(msg)


class CredentialSettingsError(AccountSettingsError):
    """A variable of stored credentials holds a value that is not accepted.

    It is an :class:`AccountSettingsError`, so a start that reports a bad account variable reports
    this one the same way. The message names the variable and the rule, never the value.
    """


@dataclass(frozen=True)
class CredentialSettings:
    """The encryption key of stored credentials and the token of the ``worker`` account, for ``sync-api``."""

    encryption_key: bytes = field(repr=False)
    worker_token: str = field(repr=False)


@dataclass(frozen=True)
class WorkerSettings:
    """The address of the Sync API and the token that a ``sync-worker`` presents to it."""

    api_url: str
    token: str = field(repr=False)


def _encryption_key(env: Mapping[str, str]) -> bytes:
    """Return the decoded encryption key.

    Raises:
        CredentialSettingsError: the key is unset, empty, not base64, or not 32 bytes once decoded.
    """
    value = env.get(ENCRYPTION_KEY_ENV, "").strip()
    if not value:
        msg = f"{ENCRYPTION_KEY_ENV} must be set: it is the base64 encoding of the 32-byte key of stored credentials"
        raise CredentialSettingsError(msg)
    try:
        key = base64.b64decode(value, validate=True)
    except ValueError:
        # `binascii.Error` for a character or a padding that is not base64, `ValueError` for a
        # character that is not ASCII. Never the error text: it can quote the value.
        msg = f"{ENCRYPTION_KEY_ENV} must be base64 text"
        raise CredentialSettingsError(msg) from None
    if len(key) != ENCRYPTION_KEY_BYTES:
        msg = f"{ENCRYPTION_KEY_ENV} must decode to {ENCRYPTION_KEY_BYTES} bytes"
        raise CredentialSettingsError(msg)
    return key


def _worker_token(env: Mapping[str, str]) -> str:
    """Return the token of the ``worker`` account.

    Raises:
        CredentialSettingsError: the token is unset or empty, or breaks a rule of the ``admin`` token.
    """
    token = env.get(WORKER_TOKEN_ENV, "")
    if not token:
        msg = f"{WORKER_TOKEN_ENV} must be set: it is the token of the worker account"
        raise CredentialSettingsError(msg)
    _check_environment_token(WORKER_TOKEN_ENV, token, CredentialSettingsError)
    return token


def credential_settings(environ: Mapping[str, str] | None = None) -> CredentialSettings:
    """Return the validated variables of stored credentials that a ``sync-api`` process requires at its start.

    Raises:
        CredentialSettingsError: the encryption key is unset, empty, not base64 or not 32 bytes
            once decoded; or the worker token is unset, empty, shorter than 16 characters, holds
            a character that is not printable ASCII, starts or ends with a space, starts with
            ``ifs_pat_`` or ``ifs_ses_``, or equals the token of the ``admin`` account.
    """
    env = os.environ if environ is None else environ
    key = _encryption_key(env)
    token = _worker_token(env)
    _check_differs_from_admin_token(env, token)
    return CredentialSettings(encryption_key=key, worker_token=token)


def _check_differs_from_admin_token(env: Mapping[str, str], token: str) -> None:
    """Refuse a worker token equal to the token of the ``admin`` account.

    Raises:
        CredentialSettingsError: the two variables hold the same value.
    """
    admin_token = env.get(ADMIN_ACCOUNT_TOKEN_ENV, "")
    # A start-up check of two values the operator already holds: no timing to protect.
    if admin_token and token == admin_token:
        msg = f"{WORKER_TOKEN_ENV} must differ from {ADMIN_ACCOUNT_TOKEN_ENV}"
        raise CredentialSettingsError(msg)


def worker_account_token(environ: Mapping[str, str] | None = None) -> str | None:
    """Return the token of the ``worker`` account that ``sync-api`` applies, or ``None`` when it is unset.

    An empty value counts as unset. A ``sync-api`` process refuses to start without the variable
    (``serve.build_process_service``), so only an application that a test builds in its own
    process gets ``None``, and it applies no ``worker`` account; the rules of a value that is set
    are those of :func:`credential_settings`.

    Raises:
        CredentialSettingsError: the token is shorter than 16 characters, holds a character that is
            not printable ASCII, starts or ends with a space, starts with ``ifs_pat_`` or
            ``ifs_ses_``, or equals the token of the ``admin`` account.
    """
    env = os.environ if environ is None else environ
    if not env.get(WORKER_TOKEN_ENV, ""):
        return None
    token = _worker_token(env)
    _check_differs_from_admin_token(env, token)
    return token


def encryption_key(environ: Mapping[str, str] | None = None) -> bytes | None:
    """Return the decoded key of stored credentials that ``sync-api`` uses, or ``None`` when it is unset.

    An empty value counts as unset. A ``sync-api`` process refuses to start without the variable
    (``serve.build_process_service``), so only an application that a test builds in its own
    process gets ``None``, and its credential routes answer ``503
    credential-key-not-configured``; a value that is set must follow the rules of
    :func:`credential_settings`.

    Raises:
        CredentialSettingsError: the key is not base64, or not 32 bytes once decoded.
    """
    env = os.environ if environ is None else environ
    if not env.get(ENCRYPTION_KEY_ENV, "").strip():
        return None
    return _encryption_key(env)


def worker_settings(environ: Mapping[str, str] | None = None) -> WorkerSettings:
    """Return the validated variables that a ``sync-worker`` reads to reach the Sync API.

    Raises:
        CredentialSettingsError: the worker token breaks a rule of :func:`credential_settings`
            other than the comparison with the ``admin`` token, which a worker does not hold; or
            the address is unset, empty, has a space at either end, is not an ``http://`` or
            ``https://`` address with a host, or holds a user name or password.
    """
    env = os.environ if environ is None else environ
    token = _worker_token(env)
    address = env.get(WORKER_API_URL_ENV, "")
    if not address:
        msg = f"{WORKER_API_URL_ENV} must be set: it is the address of the Sync API, for example http://sync-api:8000"
        raise CredentialSettingsError(msg)
    try:
        parts = urlsplit(address)
        hostname = parts.hostname
    except ValueError:
        parts, hostname = None, None
    if parts is None or address != address.strip() or parts.scheme not in {"http", "https"} or not hostname:
        msg = (
            f"{WORKER_API_URL_ENV} must be an http:// or https:// address with a host, for example http://sync-api:8000"
        )
        raise CredentialSettingsError(msg)
    if parts.username is not None or parts.password is not None:
        # A password in the address would reach every log line that names the address.
        msg = f"{WORKER_API_URL_ENV} must not hold a user name or password"
        raise CredentialSettingsError(msg)
    return WorkerSettings(api_url=address, token=token)


def session_idle_seconds(environ: Mapping[str, str] | None = None) -> int:
    """Return the period without activity, in seconds, after which a session ends.

    Unset or empty means the default of 28800 seconds.

    Raises:
        AccountSettingsError: the value is not a whole number from 60 to 999999999999.
    """
    env = os.environ if environ is None else environ
    value = env.get(SESSION_IDLE_SECONDS_ENV, "").strip()
    if not value:
        return SESSION_IDLE_SECONDS_DEFAULT
    # The length is checked first: Python refuses to convert a very long text of digits.
    if (
        not (value.isascii() and value.isdigit())
        or len(value) > _SESSION_IDLE_SECONDS_MAX_DIGITS
        or not SESSION_IDLE_SECONDS_MINIMUM <= int(value) <= SESSION_IDLE_SECONDS_MAXIMUM
    ):
        msg = f"{SESSION_IDLE_SECONDS_ENV} {_SESSION_IDLE_SECONDS_RULE}"
        raise AccountSettingsError(msg)
    return int(value)


class HealthSettingsError(ValueError):
    """A health setting holds a value that is not accepted; the message names the variable, not the value."""


def _whole_number(value: str, max_digits: int) -> int | None:
    """Return the value as a whole number when it holds only ASCII digits, else None."""
    if not (value.isascii() and value.isdigit()) or len(value) > max_digits:
        return None
    return int(value)


def health_check_timeout_seconds(environ: Mapping[str, str] | None = None) -> int:
    """Return the time limit, in seconds, of each health check and of the work-pool read.

    Unset means the default of 3 seconds. An empty value is refused.

    Raises:
        HealthSettingsError: the value is not a whole number from 1 to 60.
    """
    env = os.environ if environ is None else environ
    value = env.get(HEALTH_CHECK_TIMEOUT_ENV)
    if value is None:
        return HEALTH_CHECK_TIMEOUT_DEFAULT
    seconds = _whole_number(value.strip(), len(str(HEALTH_CHECK_TIMEOUT_MAXIMUM)))
    if seconds is None or not HEALTH_CHECK_TIMEOUT_MINIMUM <= seconds <= HEALTH_CHECK_TIMEOUT_MAXIMUM:
        msg = (
            f"{HEALTH_CHECK_TIMEOUT_ENV} must be a whole number of seconds "
            f"from {HEALTH_CHECK_TIMEOUT_MINIMUM} to {HEALTH_CHECK_TIMEOUT_MAXIMUM}"
        )
        raise HealthSettingsError(msg)
    return seconds


def health_min_workers(environ: Mapping[str, str] | None = None) -> int:
    """Return the number of live workers below which the health report is unhealthy.

    Unset means the default of 1. An empty value is refused.

    Raises:
        HealthSettingsError: the value is not a whole number from 1 to 999999999.
    """
    env = os.environ if environ is None else environ
    value = env.get(HEALTH_MIN_WORKERS_ENV)
    if value is None:
        return HEALTH_MIN_WORKERS_DEFAULT
    minimum = _whole_number(value.strip(), _HEALTH_MIN_WORKERS_MAX_DIGITS)
    if minimum is None or not HEALTH_MIN_WORKERS_MINIMUM <= minimum <= HEALTH_MIN_WORKERS_MAXIMUM:
        msg = (
            f"{HEALTH_MIN_WORKERS_ENV} must be a whole number "
            f"from {HEALTH_MIN_WORKERS_MINIMUM} to {HEALTH_MIN_WORKERS_MAXIMUM}"
        )
        raise HealthSettingsError(msg)
    return minimum


class AdapterSettingsError(ValueError):
    """An adapter file setting holds a value that is not accepted; the message names the variable, not the value."""


def _adapter_limit(env: Mapping[str, str], name: str, default: int) -> int:
    """Return the limit that the variable names, or the default when the variable is unset.

    Raises:
        AdapterSettingsError: the value is not a whole number from 1 to 999999999999.
    """
    value = env.get(name)
    if value is None:
        return default
    limit = _whole_number(value.strip(), _ADAPTER_LIMIT_MAX_DIGITS)
    if limit is None or not 1 <= limit <= ADAPTER_LIMIT_MAXIMUM:
        msg = f"{name} must be a whole number from 1 to {ADAPTER_LIMIT_MAXIMUM}"
        raise AdapterSettingsError(msg)
    return limit


def adapter_unpacked_max_bytes(environ: Mapping[str, str] | None = None) -> int:
    """Return the largest size, in bytes, of the directory of one installed version.

    Unset means the default of 256 MiB. An empty value is refused.

    Raises:
        AdapterSettingsError: the value is not a whole number from 1 to 999999999999.
    """
    env = os.environ if environ is None else environ
    return _adapter_limit(env, ADAPTER_UNPACKED_MAX_BYTES_ENV, ADAPTER_UNPACKED_MAX_BYTES_DEFAULT)


def adapter_max_members(environ: Mapping[str, str] | None = None) -> int:
    """Return the largest number of files of the directory of one installed version.

    Unset means the default of 40000. An empty value is refused.

    Raises:
        AdapterSettingsError: the value is not a whole number from 1 to 999999999999.
    """
    env = os.environ if environ is None else environ
    return _adapter_limit(env, ADAPTER_MAX_MEMBERS_ENV, ADAPTER_MAX_MEMBERS_DEFAULT)


def adapter_unpack_dir(environ: Mapping[str, str] | None = None) -> Path | None:
    """Return the directory where a ``sync-worker`` unpacks an adapter file, or ``None`` when it is unset.

    ``None`` means the scratch directory of the stage. The path is returned as written: it is not
    resolved and the directory is not read, because the process that validates the value is not
    always the process that unpacks.

    Raises:
        AdapterSettingsError: the value is empty, has a space at either end, or is not an absolute path.
    """
    env = os.environ if environ is None else environ
    value = env.get(ADAPTER_UNPACK_DIR_ENV)
    if value is None:
        return None
    if not value or value != value.strip() or not Path(value).is_absolute():
        msg = f"{ADAPTER_UNPACK_DIR_ENV} must be an absolute path, with no space at either end"
        raise AdapterSettingsError(msg)
    return Path(value)


def validate_settings() -> None:
    """Refuse to start the service when a setting holds a value that is not accepted.

    The variables of the ``admin`` account are not read here: the served application reads them
    once, applies them and removes the password from the environment of the process.

    Raises:
        ValueError: A setting holds a value that is not accepted; the message names the variable.
    """
    approval_required()
    automatic_resume_enabled()
    session_idle_seconds()
    health_check_timeout_seconds()
    health_min_workers()
    adapter_unpacked_max_bytes()
    adapter_max_members()
    adapter_source_max_bytes()
    runtime_package_indexes()


def adapter_source_max_bytes(environ: Mapping[str, str] | None = None) -> int:
    """Return the largest size, in bytes, of one source archive.

    Unset means the default of 16 MiB. An empty value is refused.

    Raises:
        AdapterSettingsError: the value is not a whole number from 1 to 999999999999.
    """
    env = os.environ if environ is None else environ
    return _adapter_limit(env, ADAPTER_SOURCE_MAX_BYTES_ENV, ADAPTER_SOURCE_MAX_BYTES_DEFAULT)


def _set_value(env: Mapping[str, str], name: str) -> str | None:
    """Return the value of a package index setting, or ``None`` when it is unset or holds only spaces."""
    value = env.get(name)
    return value if value is not None and value.strip() else None


def _checked_index_address(name: str, address: str) -> str:
    """Return ``address`` when it keeps the rules of a package index.

    Raises:
        AdapterSettingsError: the message names the variable and the rule, never the address.
    """
    refusal = index_address_refusal(address)
    if refusal is not None:
        msg = f"each address of {name} {refusal}"
        raise AdapterSettingsError(msg)
    return address


def _netrc_entries(path: str, variable: str) -> dict[str, tuple[str | None, str | None]]:
    """Return the ``login`` and the ``password`` of each ``machine`` entry of the netrc file, by host in lower case.

    The ``default`` entry is left out: a password never goes to a host that the file does not name.

    Raises:
        AdapterSettingsError: the file does not exist, cannot be read, or is not a netrc file.
    """
    try:
        parsed = netrc.netrc(path)
    except (OSError, ValueError, netrc.NetrcParseError):
        msg = f"{variable} names a file that does not exist, cannot be read or is not a netrc file"
        raise AdapterSettingsError(msg) from None
    entries: dict[str, tuple[str | None, str | None]] = {}
    for host, (login, _account, password) in parsed.hosts.items():
        if host == "default":
            continue
        entries.setdefault(host.lower(), (login or None, password or None))
    return entries


def runtime_package_indexes(environ: Mapping[str, str] | None = None) -> PackageIndexSetting:
    """Return the package indexes of a sync worker and of the Sync API, with their user names and passwords.

    ``INFRAHUB_SYNC_RUNTIME_INDEX_URL`` is the main index; empty or unset means the public Python
    Package Index (T228). ``INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`` holds the additional indexes,
    separated by spaces, in their order. ``INFRAHUB_SYNC_RUNTIME_NETRC_FILE`` names the optional
    netrc file of the user names and passwords: each index takes the ``login`` and the ``password``
    of the ``machine`` entry of its host, compared without regard to letter case; two indexes on one
    host share one entry; the ``default`` entry is not used, and ``uv`` never reads the file.
    A sync worker installs a version with these indexes, and the Sync API reads the metadata of
    each locked wheel from them during an install (FR-065, FR-066, FR-068).

    Raises:
        AdapterSettingsError: an address is not HTTPS, holds a user, a password, a query or a
            fragment, or is named twice, or the netrc file cannot be read. The message names the
            variable, never its value.
    """
    env = os.environ if environ is None else environ
    return _package_indexes(env, RUNTIME_INDEX_URL_ENV, RUNTIME_EXTRA_INDEX_URLS_ENV, RUNTIME_NETRC_FILE_ENV)


def _package_indexes(env: Mapping[str, str], main_name: str, extra_name: str, netrc_name: str) -> PackageIndexSetting:
    """Return the indexes that three variables of ``env`` name; see :func:`runtime_package_indexes`."""
    main = _checked_index_address(main_name, _set_value(env, main_name) or PUBLIC_PACKAGE_INDEX)
    additional = [
        _checked_index_address(extra_name, address) for address in (_set_value(env, extra_name) or "").split()
    ]
    keys = [index_address_key(address) for address in (main, *additional)]
    if len(set(keys)) != len(keys):
        msg = f"{extra_name} names an address twice, or names the address of {main_name}"
        raise AdapterSettingsError(msg)
    netrc_file = _set_value(env, netrc_name)
    entries = {} if netrc_file is None else _netrc_entries(netrc_file, netrc_name)

    def index(address: str) -> PackageIndex:
        host = (urlsplit(address).hostname or "").lower()
        username, password = entries.get(host, (None, None))
        return PackageIndex(address, username=username, password=password)

    return PackageIndexSetting(index(main), tuple(index(address) for address in additional))


@dataclass(frozen=True)
class RuntimeNetwork:
    """The network of a sync worker or of the Sync API: indexes, proxy variables and certificates (FR-068, FR-073a).

    ``setting`` holds the package indexes with their user names and passwords. ``proxy`` holds
    the proxy variables that the environment sets, unchanged. ``ca_bundle`` is the file of
    certificates that ``install_custom_ca_bundle`` named in ``SSL_CERT_FILE``, or ``None``. No other
    variable of the environment is part of it.
    """

    setting: PackageIndexSetting
    proxy: Mapping[str, str] = field(default_factory=dict, repr=False)
    ca_bundle: Path | None = None

    @property
    def secret_values(self) -> tuple[str, ...]:
        """Return the passwords of the indexes and the secret parts of the proxy, for redaction."""
        return (*self.setting.secret_values, *proxy_secret_values(self.proxy))


def runtime_network(environ: Mapping[str, str] | None = None) -> RuntimeNetwork:
    """Return the network settings of this sync worker or Sync API, read from its environment.

    Raises:
        AdapterSettingsError: a package index setting holds a value that is not accepted.
    """
    env = os.environ if environ is None else environ
    bundle = env.get("SSL_CERT_FILE")
    return RuntimeNetwork(
        setting=runtime_package_indexes(env),
        proxy=proxy_environment(env),
        ca_bundle=Path(bundle) if bundle else None,
    )
