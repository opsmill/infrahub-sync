# pylint: disable=too-many-lines  # every account action and its refusals, for admin, worker and other accounts
"""What the account routes of the Sync API do: the requests, the answers and the actions.

``account_routes`` declares the routes and calls one function of this module for each. A function
reads the product store, the clock and the free-text check through the ``RunService`` it is given.

- ``sign_in`` and ``sign_out`` open and end a session.
- ``create_account``, ``list_accounts``, ``read_account``, ``update_account`` (state and level),
  ``set_account_password``, ``unlock_account``, ``delete_account``, ``list_account_tokens`` and
  ``delete_account_token`` are account management actions. Delegated managers can act on eligible ordinary peers.
- ``change_own_password``, ``list_own_tokens``, ``create_own_token`` and ``delete_own_token`` are the
  actions of an account on itself.

Each accepted change writes one audit event that names the account acted on by its identifier.
The store writes the event in the transaction of the change, so a failure of either writes
neither. ``update_account`` writes a change of state and a change of level in two transactions.
The events of refusals, which change nothing else, are written on their own.

No function of this module puts a password, a token value, a session token, a digest or a hash in
a log line, an exception or an audit record. A session token is in one place, the answer of a
sign-in, and the value of an API token is in one place, the answer of its creation.
"""

from __future__ import annotations

import re
from contextlib import contextmanager, suppress
from datetime import datetime  # noqa: TC003 - Pydantic reads the annotation of a field when the class is built.
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import uuid4

import structlog
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator

from infrahub_sync.account_roles import Role, effective_permissions
from infrahub_sync.client.models import (
    ACCOUNT_NAME_PATTERN,
    REASON_MAX_LENGTH,
    RoleChangeRequest,
    RoleChangeResource,
    RoleRequestPage,
    RoleRequestResource,
)
from infrahub_sync.product_store import MutationReceipt
from infrahub_sync.product_store.accounts import (
    ACCOUNT_ID_PREFIX,
    SIGN_IN_NAME_MAX_LENGTH,
    AccountAuthority,
    AccountNameTakenError,
    AccountNotActiveError,
    AccountTokenNameTakenError,
    RoleDecisionError,
    SignInAttemptsFullError,
    name_key,
)

from . import credentials
from .auth import is_worker_account
from .events import (
    ACCOUNT_CREATED,
    ACCOUNT_DELETED,
    ACCOUNT_DISABLED,
    ACCOUNT_ENABLED,
    ACCOUNT_LEVEL_SET,
    ACCOUNT_PASSWORD_CHANGED,
    ACCOUNT_PASSWORD_SET,
    ACCOUNT_REFUSED,
    ACCOUNT_ROLE_CHANGED,
    ACCOUNT_SIGNED_IN,
    ACCOUNT_SIGNED_OUT,
    ACCOUNT_TOKEN_CREATED,
    ACCOUNT_TOKEN_DELETED,
    ACCOUNT_UNLOCKED,
    account_event,
)
from .presentation import deleted_account_placeholder, display_name
from .service import REASON_REFUSED_MESSAGE, RunService, ServiceAPIError
from .settings import (
    ADMIN_ACCOUNT_PASSWORD_ENV,
    ADMIN_ACCOUNT_TOKEN_ENV,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    WORKER_TOKEN_ENV,
    session_idle_seconds,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from infrahub_sync.product_store import Account, AccountToken, AuditEvent
    from infrahub_sync.product_store.models import AccountRoleRequest

    from .auth import Principal

TOKEN_NAME_MAX_LENGTH = 64
# The names no account can be created with, in any letter case: the accounts that the environment
# manages, and the values a record holds when no account applies.
RESERVED_ACCOUNT_NAMES = frozenset({"admin", "worker", "unknown", "unauthenticated"})
# One message for a wrong name, a wrong password, a disabled account and a name that is refused
# after repeated failures, so that an answer does not show which of them happened (FR-003).
SIGN_IN_REFUSED_MESSAGE = "the account name or the password was not accepted"
SIGN_IN_BUSY_MESSAGE = "too many sign-ins are in progress; try again in a few seconds"
NOT_A_SESSION_MESSAGE = "this request presents an API token; only a session can be signed out"
ADMINISTRATOR_REQUIRED_MESSAGE = "administrator access is required"
ACCOUNT_NOT_FOUND_MESSAGE = "no account has this name"
ACCOUNT_NAME_INVALID_MESSAGE = (
    "an account name has 1 to 64 characters among letters, digits, '.', '_', '@' and '-', starts with a "
    "letter or a digit, and is not a name that the product reserves"
)
ACCOUNT_NAME_TAKEN_MESSAGE = "an account already has this name"
ADMINISTRATOR_WITH_ROLES_MESSAGE = (
    "an administrator can do everything that a role allows: give either the administrator level or roles"
)
PASSWORD_TOO_SHORT_MESSAGE = f"a password has at least {PASSWORD_MIN_LENGTH} characters"
PASSWORD_TOO_LONG_MESSAGE = f"a password has at most {PASSWORD_MAX_LENGTH} characters"
PASSWORD_INVALID_MESSAGE = "a password holds only characters that UTF-8 can encode"
# The event of the log line that tells the operator that a stored password hash cannot be read.
PASSWORD_HASH_UNREADABLE_EVENT = "account_password_hash_unreadable"
# One message for a wrong current password and for a name that is refused after repeated failures.
CURRENT_PASSWORD_REFUSED_MESSAGE = "the current password was not accepted"
TOKEN_NAME_TAKEN_MESSAGE = "the account already has a token with this name"
TOKEN_NOT_FOUND_MESSAGE = "the account has no token with this identifier"
TOKEN_NAME_REFUSED_MESSAGE = "name must not contain a secret or a token"
EXPIRY_IN_THE_PAST_MESSAGE = "expires_at must be a time in the future"
NO_CHANGE_MESSAGE = "the request names no change; give 'disabled', 'administrator' or both"
_REASON_MESSAGE = "reason must be printable and trimmed"
_TOKEN_NAME_MESSAGE = "a token name must be printable and trimmed"
_ENVIRONMENT_MANAGED_MESSAGE = (
    "the environment of the Sync API manages this account; change {variable} and restart the Sync API"
)
_ADMIN_STATE_MESSAGE = (
    "admin is always an active administrator that the environment defines; it cannot be disabled, deleted "
    "or have its level changed"
)
_WORKER_MESSAGE = (
    "worker is the account of the workers that the environment defines; it has no password and cannot be "
    "changed; change {variable} and restart the Sync API to replace its token"
)

_ACCOUNT_NAME = re.compile(ACCOUNT_NAME_PATTERN)

logger = structlog.get_logger(__name__)

AccountState = Literal["active", "disabled", "all"]


def printable_reason(value: str | None) -> str | None:
    """Refuse a reason that is not printable and trimmed, as a configuration request does.

    PostgreSQL stores no NUL character in a text: such a reason would fail the write of the event
    after the action is done.
    """
    if value is not None and (value != value.strip() or not value.isprintable()):
        raise ValueError(_REASON_MESSAGE)
    return value


Reason = Annotated[str | None, Field(min_length=1, max_length=REASON_MAX_LENGTH), AfterValidator(printable_reason)]


class _SecretRequest(BaseModel):
    """A request that can hold a password: no field is trimmed, echoed in an error or printed."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    def __repr__(self) -> str:
        """Show no field: a field is what a caller typed or a secret."""
        return f"{type(self).__name__}()"

    __str__ = __repr__


class SignInRequest(_SecretRequest):
    """The name and the password of a sign-in.

    Neither field has a length rule here: a value that is too long or empty gets the answer of a
    wrong password, not the answer of a request that does not match the schema.
    """

    name: str
    password: str


class CreateAccountRequest(_SecretRequest):
    """The name, the first password, the level and the roles of a new account.

    The name and the password have no rule here: each rule has its own refusal code. A role that
    appears twice counts once. An administrator, or an Account Manager that holds a role, grants it
    with the creation; for any other role, the creation records a pending request of the Account
    Manager, which an administrator decides.
    """

    name: str
    password: str
    administrator: StrictBool = False
    # A repeated role counts once, so the bound on what is sent leaves room for repeats.
    roles: list[Role] = Field(default_factory=list, max_length=4 * len(Role))
    reason: Reason = None

    @field_validator("roles")
    @classmethod
    def _distinct_roles(cls, roles: list[Role]) -> list[Role]:
        """Keep each role once, in the order it was first sent."""
        return list(dict.fromkeys(roles))


class UpdateAccountRequest(BaseModel):
    """The change of the state of an account, of its level, or of both.

    ``disabled`` disables the account or enables it again. ``administrator`` sets its level. A
    field left out keeps its value.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    disabled: StrictBool | None = None
    administrator: StrictBool | None = None
    reason: Reason = None


class SetPasswordRequest(_SecretRequest):
    """The new password that an administrator gives an account."""

    new_password: str
    reason: Reason = None


class ChangePasswordRequest(_SecretRequest):
    """The current password of the caller and the password that replaces it."""

    current_password: str
    new_password: str
    reason: Reason = None


class UnlockRequest(BaseModel):
    """The optional reason for ending the refusal of an account's sign-ins."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reason: Reason = None


class CreateTokenRequest(BaseModel):
    """The name of a new API token and, when it has one, its expiry date with a time zone."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX_LENGTH)
    expires_at: AwareDatetime | None = None
    reason: Reason = None

    @field_validator("name")
    @classmethod
    def _require_printable_name(cls, value: str) -> str:
        if value != value.strip() or not value.isprintable():
            raise ValueError(_TOKEN_NAME_MESSAGE)
        return value


class AccountResource(BaseModel):
    """What an answer shows of an account: never its identifier and never its password hash."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    roles: tuple[Role, ...] = ()
    handoff_required_for: tuple[str, ...] = ()
    administrator: bool
    disabled: bool
    environment_managed: bool
    created_at: datetime
    sign_in_refused_until: datetime | None = None


class CreatedAccountResource(AccountResource):
    """The answer of a creation: the account, and the roles requested for it that an administrator must decide."""

    requested_roles: tuple[Role, ...] = ()


class DeletedAccountResource(BaseModel):
    """The answer of a deletion: what every record of the account displays from now on."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    placeholder: str


class SessionResource(BaseModel):
    """The answer of a sign-in: the session token, the account and the idle period of a session.

    The token is returned once. The store keeps its digest only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str
    account: AccountResource
    idle_seconds: int

    def __repr__(self) -> str:
        """Show the account name only, so that no log line or traceback holds the session token."""
        return f"SessionResource(account={self.account.name!r})"

    __str__ = __repr__


class TokenResource(BaseModel):
    """What an answer shows of an API token: never its value and never its digest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token_id: str
    name: str
    created_at: datetime
    expires_at: datetime | None = None
    last_used_at: datetime | None = None


class CreatedTokenResource(TokenResource):
    """The answer of the creation of an API token: the token and its value, returned this once."""

    token: str

    def __repr__(self) -> str:
        """Show the token name only, so that no log line or traceback holds the value."""
        return f"CreatedTokenResource(name={self.name!r})"

    __str__ = __repr__


def sign_in_refused() -> ServiceAPIError:
    """Return the one refusal of a sign-in, whatever its cause."""
    return ServiceAPIError(401, "sign-in-refused", SIGN_IN_REFUSED_MESSAGE)


def _event(
    service: RunService,
    event_type: str,
    *,
    actor: str,
    account_id: str,
    operation: str,
    reason: str | None = None,
) -> AuditEvent:
    """Return the event of an accepted account action, which the store writes with the action."""
    return account_event(
        event_type,
        actor=actor,
        account_id=account_id,
        operation=operation,
        reason=reason,
        created_at=service.accounts.now(),
    )


def is_countable_name(name: str) -> bool:
    """Return whether failed sign-ins are counted for this name: 1 to 64 characters that can be stored.

    No character is NUL, and UTF-8 can encode each one.
    """
    # The lower-case form of a name can be longer than the name, and it is the stored key.
    # PostgreSQL stores no NUL character in a text, so a name that holds one is never read there.
    return (
        0 < len(name) <= SIGN_IN_NAME_MAX_LENGTH
        and len(name_key(name)) <= SIGN_IN_NAME_MAX_LENGTH
        and "\x00" not in name
        and credentials.is_encodable(name)
    )


def sign_in_refused_until(service: RunService, name: str) -> datetime | None:
    """Return the time until which a sign-in for this name is refused, or nothing when it is not."""
    attempt = service.accounts.projection.read_sign_in_attempt(name)
    if attempt is None or attempt.refused_until is None or attempt.refused_until <= service.accounts.now():
        return None
    return attempt.refused_until


def record_failed_sign_in(service: RunService, name: str) -> None:
    """Count one failed sign-in, or one wrong current password, for this name.

    The fifth failure in 15 minutes refuses the name for 15 minutes. A failure for a name that is
    refused is not counted. A new name is not recorded when the table is full of refusals in
    force: the caller answers the same refusal.
    """
    with suppress(SignInAttemptsFullError):
        service.accounts.projection.record_sign_in_failure(name, now=service.accounts.now())


def clear_failed_sign_ins(service: RunService, name: str) -> bool:
    """Forget the failed sign-ins of this name, which ends a refusal. Return whether there were any."""
    return service.accounts.projection.clear_sign_in_attempts(name)


def verify_account_password(account: Account | None, password: str, *, admit: Callable[[], bool] | None = None) -> bool:
    """Check a password against the hash of an account, with one hash computation in every case.

    A name with no account and an account with no password are checked against a fixed hash, so
    the duration of the check does not show whether the account exists. The check holds one place
    of the gate of the process. ``admit`` is called once the place is held, immediately before the
    check: see ``VerificationGate.verify``.

    A stored hash that cannot be read verifies no password, as a wrong password does, and is
    logged with the identifier of the account, never the hash.

    Raises:
        ServiceAPIError: ``503 sign-in-busy`` when no place of the gate became free in time.
        credentials.VerificationNotAdmittedError: ``admit`` returned false; nothing was checked.
    """
    stored_hash = None if account is None else account.password_hash
    gate = credentials.PASSWORD_VERIFICATION_GATE
    checked_hash = credentials.no_account_hash() if stored_hash is None else stored_hash
    try:
        verified = gate.verify(password, checked_hash, admit=admit)
    except credentials.SignInBusyError:
        raise ServiceAPIError(503, "sign-in-busy", SIGN_IN_BUSY_MESSAGE) from None
    if (
        not verified
        and account is not None
        and stored_hash is not None
        and not credentials.is_readable_hash(stored_hash)
    ):
        # The answer and the count stay those of a wrong password; the log line holds no hash.
        logger.warning(PASSWORD_HASH_UNREADABLE_EVENT, account_id=account.account_id)
    return verified and stored_hash is not None


def _check_password_of_name(service: RunService, name: str, account: Account | None, password: str) -> bool | None:
    """Check a password for a name while no other check of the name runs in the process.

    The refusal of the name is read again once a place of the gate is held, immediately before
    the check, and a failure is counted before the next check of the name starts. Return nothing
    when the name became refused while the request waited: no password was checked and nothing
    was counted. Otherwise return whether the password verified, after counting a failure.

    Raises:
        ServiceAPIError: ``503 sign-in-busy``.
    """
    try:
        with credentials.one_check_per_name(name_key(name)):
            try:
                verified = verify_account_password(
                    account, password, admit=lambda: sign_in_refused_until(service, name) is None
                )
            except credentials.VerificationNotAdmittedError:
                return None
            if not verified or account is None or account.disabled or account.deleted_at is not None:
                record_failed_sign_in(service, name)
                return False
            return True
    except credentials.SignInBusyError:
        # The check of another request for the name did not end within the wait of the gate.
        raise ServiceAPIError(503, "sign-in-busy", SIGN_IN_BUSY_MESSAGE) from None


def account_resource(
    account: Account, *, refused_until: datetime | None = None, handoff_required_for: tuple[str, ...] = ()
) -> AccountResource:
    """Return what an answer shows of an account; ``refused_until`` is a refusal that is in force.

    Raises:
        ValueError: the account is deleted, so it has no name to show.
    """
    if account.name is None:
        msg = "a deleted account has no resource"
        raise ValueError(msg)
    return AccountResource(
        name=account.name,
        roles=account.roles,
        handoff_required_for=handoff_required_for,
        administrator=account.administrator,
        disabled=account.disabled,
        environment_managed=account.environment_managed,
        created_at=account.created_at,
        sign_in_refused_until=refused_until,
    )


def token_resource(token: AccountToken) -> TokenResource:
    """Return what an answer shows of an API token."""
    return TokenResource(
        token_id=token.token_id,
        name=token.name,
        created_at=token.created_at,
        expires_at=token.expires_at,
        last_used_at=token.last_used_at,
    )


def sign_in(service: RunService, body: SignInRequest, path: str) -> SessionResource:
    """Open a session for the account of a name and a password, or refuse with one answer."""
    name = body.name
    if not is_countable_name(name) or not _is_checkable_password(body.password):
        # No account can have this name or this password. Nothing is read, checked or written.
        raise sign_in_refused()
    if sign_in_refused_until(service, name) is not None:
        # Before the password check: the attempt is not counted and the refusal does not move.
        service.record_authentication_refusal(path, "sign-in-refused")
        raise sign_in_refused()
    account = service.accounts.projection.lookup_account_by_name(name)
    # The refusal is read again once the check can start, and is answered in the same way.
    checked = _check_password_of_name(service, name, account, body.password)
    # The `worker` account is refused after the check, so its refusal costs one hash computation
    # as every other refusal does; it has no password, and this holds even if one were stored.
    if not checked or account is None or is_worker_account(account):
        # The record holds one reason for every cause, and no name.
        service.record_authentication_refusal(path, "sign-in-refused")
        raise sign_in_refused()
    token = credentials.new_session_token()
    try:
        # One transaction: inserted only while the account is active with the checked password.
        service.accounts.projection.create_account_session(
            account.account_id,
            digest=credentials.digest(token),
            now=service.accounts.now(),
            signed_in=account,
            event=_event(
                service, ACCOUNT_SIGNED_IN, actor=account.account_id, account_id=account.account_id, operation="sign-in"
            ),
            secrets=service.accounts.secrets,
        )
    except AccountNotActiveError:
        # The account was disabled, deleted or given a new password during the check.
        service.record_authentication_refusal(path, "sign-in-refused")
        raise sign_in_refused() from None
    return SessionResource(token=token, account=_resource(service, account), idle_seconds=session_idle_seconds())


def sign_out(service: RunService, principal: Principal) -> None:
    """End the session that the request presented."""
    if principal.kind != "session" or principal.session_id is None:
        raise ServiceAPIError(422, "not-a-session", NOT_A_SESSION_MESSAGE)
    service.accounts.projection.delete_account_session(
        principal.session_id,
        event=_event(
            service, ACCOUNT_SIGNED_OUT, actor=principal.actor, account_id=principal.actor, operation="sign-out"
        ),
        secrets=service.accounts.secrets,
    )


def require_account_access(
    service: RunService, principal: Principal, operation: str, *, administrator: bool = False
) -> None:
    """Require an administrator or a delegated manager where the operation allows it.

    Raises:
        ServiceAPIError: ``403 forbidden``.
    """
    if principal.administrator or (not administrator and Role.ACCOUNT_MANAGER in principal.roles):
        return
    service.record_account_event(
        ACCOUNT_REFUSED,
        actor=principal.actor,
        account_id=principal.actor,
        operation=operation,
        outcome="refused-authorization",
    )
    raise ServiceAPIError(
        403,
        "forbidden",
        ADMINISTRATOR_REQUIRED_MESSAGE if administrator else "account manager or administrator access is required",
    )


def _refuse_secret_text(service: RunService, principal: Principal, operation: str, parameter: str) -> ServiceAPIError:
    """Record the refusal of a free text that holds a secret or a token prefix; return the error.

    The event holds no reason: a token that the process cannot list would be stored as it was sent.
    """
    service.record_account_event(
        ACCOUNT_REFUSED,
        actor=principal.actor,
        account_id=principal.actor,
        operation=operation,
        outcome="refused-secret-parameter",
    )
    message = REASON_REFUSED_MESSAGE if parameter == "reason" else TOKEN_NAME_REFUSED_MESSAGE
    return ServiceAPIError(422, "secret-parameter-refused", message)


def _require_safe_reason(service: RunService, principal: Principal, operation: str, reason: str | None) -> None:
    """Refuse a ``reason`` that holds a secret of the process or the prefix of a token, before any record of it."""
    if reason is not None and not service.accounts.accepts_free_text(reason):
        raise _refuse_secret_text(service, principal, operation, "reason")


def _require_account_name(name: str) -> None:
    """Refuse a name that no new account can have (research R8).

    A name that holds the prefix of a token is refused too: a token pasted as a name would be
    stored and shown as it was sent.
    """
    key = name.lower()
    if (
        _ACCOUNT_NAME.fullmatch(name) is None
        or key in RESERVED_ACCOUNT_NAMES
        or key.startswith(ACCOUNT_ID_PREFIX)
        or credentials.contains_token_prefix(name)
    ):
        raise ServiceAPIError(422, "account-name-invalid", ACCOUNT_NAME_INVALID_MESSAGE)


def _is_checkable_password(password: str) -> bool:
    """Return whether an account can have this password: 1 to 1,024 characters that UTF-8 can encode."""
    return 0 < len(password) <= PASSWORD_MAX_LENGTH and credentials.is_encodable(password)


def _require_new_password(password: str) -> None:
    """Refuse a new password that is too short, too long to be hashed, or that UTF-8 cannot encode."""
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ServiceAPIError(422, "password-too-short", PASSWORD_TOO_SHORT_MESSAGE)
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ServiceAPIError(422, "password-too-long", PASSWORD_TOO_LONG_MESSAGE)
    if not credentials.is_encodable(password):
        raise ServiceAPIError(422, "password-invalid", PASSWORD_INVALID_MESSAGE)


def _hash_new_password(password: str) -> str:
    """Return the hash to store for a new password, computed in one place of the gate of the process.

    Raises:
        ServiceAPIError: ``503 sign-in-busy`` when no place of the gate became free in time, or
            ``422 password-invalid`` when UTF-8 cannot encode the password.
    """
    try:
        return credentials.PASSWORD_VERIFICATION_GATE.hash(password)
    except credentials.SignInBusyError:
        raise ServiceAPIError(503, "sign-in-busy", SIGN_IN_BUSY_MESSAGE) from None
    except (credentials.PasswordEncodingError, UnicodeEncodeError):
        # Neither error is chained: ``UnicodeEncodeError`` holds the whole password.
        raise ServiceAPIError(422, "password-invalid", PASSWORD_INVALID_MESSAGE) from None


def _environment_managed(account: Account, variable: str | None = None) -> ServiceAPIError:
    """Return the refusal of a change to an account that the environment manages.

    For ``admin`` it names the variable of a password or a token change. For ``worker`` it names
    the variable of its token, whatever the change.
    """
    if is_worker_account(account):
        message = _WORKER_MESSAGE.format(variable=WORKER_TOKEN_ENV)
    elif variable is None:
        message = _ADMIN_STATE_MESSAGE
    else:
        message = _ENVIRONMENT_MANAGED_MESSAGE.format(variable=variable)
    return ServiceAPIError(409, "environment-managed-account", message)


def _find_account(service: RunService, name: str) -> Account:
    """Return the account with this name, in any letter case. A deleted account has no name.

    Raises:
        ServiceAPIError: ``404 account-not-found``.
    """
    account = None
    if _ACCOUNT_NAME.fullmatch(name) is not None:
        account = service.accounts.projection.lookup_account_by_name(name)
    if account is None or account.name is None or account.deleted_at is not None:
        raise ServiceAPIError(404, "account-not-found", ACCOUNT_NOT_FOUND_MESSAGE)
    return account


def _own_account(service: RunService, principal: Principal) -> Account:
    """Return the account of the caller, which the resolver read for this request.

    Raises:
        ServiceAPIError: ``401 unauthenticated`` when the account was deleted since.
    """
    account = service.accounts.projection.lookup_account(principal.actor)
    if account is None or account.name is None or account.deleted_at is not None:
        raise _unauthenticated()
    return account


def _unauthenticated() -> ServiceAPIError:
    return ServiceAPIError(401, "unauthenticated", "a valid bearer token is required")


def _resource(service: RunService, account: Account) -> AccountResource:
    """Return the resource of an account with the refusal of its sign-ins, when one is in force."""
    name = account.name
    refused_until = None if name is None else sign_in_refused_until(service, name)
    return account_resource(
        account,
        refused_until=refused_until,
        handoff_required_for=service.accounts.projection.handoff_required_for(account.account_id)
        if account.custodian_id
        else (),
    )


def create_account(service: RunService, principal: Principal, body: CreateAccountRequest) -> CreatedAccountResource:
    """Create an account with its first password; the account that asks is the actor of the events.

    The roles that the actor may grant are granted with the creation. Each other role becomes a
    pending request of the actor, recorded in the same transaction, for an administrator to decide.

    Raises:
        ServiceAPIError: ``422 secret-parameter-refused``, ``account-name-invalid``, ``password-too-short``,
            ``password-too-long``, ``password-invalid`` or ``administrator-with-roles``, ``403 forbidden``
            when the actor lost its right to manage accounts, ``409 account-name-taken``,
            ``409 account-handoff-required`` when an account that may know the password does not hold
            what a granted role allows, ``503 sign-in-busy``.
    """
    operation = "create-account"
    _require_safe_reason(service, principal, operation, body.reason)
    if body.administrator:
        require_account_access(service, principal, operation, administrator=True)
    roles = tuple(dict.fromkeys(body.roles))
    if roles and body.administrator:
        raise ServiceAPIError(422, "administrator-with-roles", ADMINISTRATOR_WITH_ROLES_MESSAGE)
    # A role the actor does not hold is a request for an administrator to decide, never a direct grant.
    granted = tuple(role for role in roles if principal.administrator or role in principal.roles)
    requested = tuple(role for role in roles if role not in granted)
    _require_account_name(body.name)
    projection = service.accounts.projection
    # Before the hash: a name that is taken costs no hash computation.
    if projection.lookup_account_by_name(body.name) is not None:
        raise ServiceAPIError(409, "account-name-taken", ACCOUNT_NAME_TAKEN_MESSAGE)
    _require_new_password(body.password)
    password_hash = _hash_new_password(body.password)
    try:
        account = projection.create_account(
            name=body.name,
            managed_by=AccountAuthority(principal.actor, principal.credential_id),
            password_hash=password_hash,
            administrator=body.administrator,
            roles=granted,
            requested_roles=requested,
            now=service.accounts.now(),
            event_for=lambda account_id: _event(
                service,
                ACCOUNT_CREATED,
                actor=principal.actor,
                account_id=account_id,
                operation=operation,
                reason=body.reason,
            ),
            role_event_for=lambda account_id, role: _event(
                service,
                ACCOUNT_ROLE_CHANGED,
                actor=principal.actor,
                account_id=account_id,
                operation=f"grant-{role.value}",
            ),
            secrets=service.accounts.secrets,
        )
    except AccountNameTakenError:
        raise ServiceAPIError(409, "account-name-taken", ACCOUNT_NAME_TAKEN_MESSAGE) from None
    except RoleDecisionError as exc:
        # The actor lost its right between the check and the write, or an account that may know
        # the password lacks what a granted role allows.
        raise decision_refusal(service, principal.actor, principal.actor, operation, str(exc)) from None
    resource = _resource(service, account)
    return CreatedAccountResource(
        **resource.model_dump(), requested_roles=tuple(sorted(requested, key=lambda role: role.value))
    )


def list_accounts(service: RunService, state: AccountState) -> list[AccountResource]:
    """Return the accounts in this state that are not deleted, by name.

    The refusal of each account is read with one store call for each account: the store has no
    read of several names, and the number of accounts is small.
    """
    disabled = {"active": False, "disabled": True, "all": None}[state]
    return [_resource(service, account) for account in service.accounts.projection.list_accounts(disabled=disabled)]


def read_account(service: RunService, name: str) -> AccountResource:
    """Return the account with this name.

    Raises:
        ServiceAPIError: ``404 account-not-found``.
    """
    return _resource(service, _find_account(service, name))


def decision_refusal(service: RunService, actor: str, target: str, operation: str, code: str) -> ServiceAPIError:
    """Record the refusal of an account decision under its fixed code, and return the error to raise."""
    messages = {
        "forbidden": (403, "this account action is forbidden"),
        "handoff-password-changed": (409, "the password changed concurrently, retry the handoff"),
        "role-request-conflict": (409, "the requested role change no longer applies or was decided differently"),
        "role-request-not-found": (404, "no role request has this identifier"),
        "account-handoff-required": (409, "an administrator must complete independent credential handoff first"),
        "idempotency-conflict": (409, "this idempotency key already identifies a different decision"),
        "account-not-found": (404, ACCOUNT_NOT_FOUND_MESSAGE),
    }
    status, message = messages[code]
    service.record_account_event(
        ACCOUNT_REFUSED, actor=actor, account_id=target, operation=operation, outcome=f"refused-{code}"
    )
    return ServiceAPIError(status, code, message)


def change_account_role(
    service: RunService, principal: Principal, name: str, body: RoleChangeRequest, key: str
) -> RoleChangeResource:
    """Apply a held role to a peer or request an administrator decision."""
    operation = f"{body.action}-{body.role.value}"
    target = _find_account(service, name)
    assert target.name is not None
    outcome = RoleChangeResource(name=target.name, role=body.role, action=body.action)
    receipt = _role_receipt(
        service,
        principal.actor,
        key,
        operation,
        target.account_id,
        body=outcome.model_dump(mode="json", exclude_none=True),
    )
    try:
        result = service.accounts.projection.decide_account_role(
            receipt,
            body.role,
            granted=body.action == "grant",
            credential_id=principal.credential_id,
            event=_event(
                service,
                ACCOUNT_ROLE_CHANGED,
                actor=principal.actor,
                account_id=target.account_id,
                operation=operation,
            ),
        )
    except RoleDecisionError as exc:
        raise decision_refusal(service, principal.actor, target.account_id, operation, str(exc)) from None
    return RoleChangeResource.model_validate(result.response_body)


def _role_receipt(
    service: RunService, actor: str, key: str, operation: str, resource_id: str, *, body: dict[str, object]
) -> MutationReceipt:
    now = service.accounts.now()
    return MutationReceipt(
        receipt_id=f"m-{uuid4().hex}",
        actor=actor,
        key_digest=sha256(key.encode()).hexdigest(),
        operation=operation,
        resource_kind="account-role",
        resource_id=resource_id,
        request_fingerprint=sha256(f"account-role:{resource_id}:{operation}".encode()).hexdigest(),
        reason=None,
        state="accepted",
        response_status=200,
        response_body=body,
        created_at=now,
        updated_at=now,
    )


def _public_requests(service: RunService, requests: tuple[AccountRoleRequest, ...]) -> tuple[RoleRequestResource, ...]:
    ids = {
        identifier
        for request in requests
        for identifier in (request.requester_id, request.target_id, request.decider_id)
        if identifier
    }
    accounts = service.accounts.projection.lookup_accounts(sorted(ids))
    return tuple(
        RoleRequestResource(
            request_id=r.request_id,
            name=display_name(accounts[r.target_id]),
            requester=display_name(accounts[r.requester_id]),
            decider=display_name(accounts[r.decider_id]) if r.decider_id else None,
            created_at=r.created_at,
            decided_at=r.decided_at,
            state=r.state,
            role=r.role,
            action=r.action,
        )
        for r in requests
    )


def role_requests(service: RunService, principal: Principal, cursor: str | None, limit: int) -> RoleRequestPage:
    """List a bounded page of all requests visible to this manager or reviewer."""
    rows = service.accounts.projection.list_role_requests(principal.actor, after=cursor or "", limit=limit + 1)
    return RoleRequestPage(
        items=_public_requests(service, rows[:limit]),
        next_cursor=rows[limit - 1].request_id if len(rows) > limit else None,
    )


def review_role_request(
    service: RunService, principal: Principal, request_id: str, decision: Literal["approve", "decline"], key: str
) -> RoleRequestResource:
    """Make one independent terminal decision and present account names."""
    receipt = _role_receipt(service, principal.actor, key, decision, request_id, body={})
    try:
        request = service.accounts.projection.review_role_request(
            receipt, approve=decision == "approve", credential_id=principal.credential_id
        )
    except RoleDecisionError as exc:
        # The account whose role the request changes; a request that does not exist names none.
        target = exc.account_id or principal.actor
        raise decision_refusal(service, principal.actor, target, "decide-role-request", str(exc)) from None
    return _public_requests(service, (request,))[0]


@contextmanager
def _refused_for(service: RunService, principal: Principal, account: Account, operation: str) -> Iterator[None]:
    """Turn a refusal of the store's recheck into the refusal of ``operation`` on ``account``."""
    try:
        yield
    except RoleDecisionError as exc:
        raise decision_refusal(service, principal.actor, account.account_id, operation, str(exc)) from None


def _manageable(service: RunService, principal: Principal, account: Account, operation: str) -> None:
    if not principal.administrator and (
        account.administrator
        or account.environment_managed
        or account.account_id == principal.actor
        or not effective_permissions(account.roles).issubset(principal.permissions)
    ):
        raise decision_refusal(service, principal.actor, account.account_id, operation, "forbidden")


def update_account(service: RunService, principal: Principal, name: str, body: UpdateAccountRequest) -> AccountResource:
    """Disable an account, which deletes its tokens and its sessions, enable it again, or set its level.

    Every refusal comes before the first change. A field whose value the account already has
    changes nothing and writes no event; each field that changes writes its own event. The
    resolver reads the account at each request, so a new level applies from the next request of
    the account, with no new sign-in.

    Only an administrator can change the level. Managers can change the state of eligible peers.

    Raises:
        ServiceAPIError: ``404 account-not-found``, ``409 environment-managed-account``,
            ``403 forbidden`` for an administrator that removes its own level and disables its
            own account in one request, or ``422 request-invalid`` for a request that names no
            change.
    """
    _require_safe_reason(service, principal, "update-account", body.reason)
    account = _find_account(service, name)
    _manageable(service, principal, account, "update-account")
    if body.administrator is not None:
        require_account_access(service, principal, "set-account-level", administrator=True)
    if body.disabled is None and body.administrator is None:
        raise ServiceAPIError(422, "request-invalid", NO_CHANGE_MESSAGE)
    if account.environment_managed:
        raise _environment_managed(account)
    if account.account_id == principal.actor and body.administrator is False and body.disabled:
        # Once its level changes, the caller can no longer disable its own account; refuse the
        # request before the level changes rather than after.
        raise decision_refusal(service, principal.actor, account.account_id, "update-account", "forbidden")
    projection, now, secrets = service.accounts.projection, service.accounts.now(), service.accounts.secrets
    if body.administrator is not None and body.administrator != account.administrator:
        try:
            projection.set_account_level(
                account.account_id,
                administrator=body.administrator,
                credential_id=principal.credential_id,
                now=now,
                event=_event(
                    service,
                    ACCOUNT_LEVEL_SET,
                    actor=principal.actor,
                    account_id=account.account_id,
                    operation="set-account-level",
                    reason=body.reason,
                ),
                secrets=secrets,
            )
        except RoleDecisionError as exc:
            raise decision_refusal(
                service, principal.actor, account.account_id, "set-account-level", str(exc)
            ) from None
    if body.disabled is not None and body.disabled != account.disabled:
        # The store writes each event in the transaction of its change.
        event = _event(
            service,
            ACCOUNT_DISABLED if body.disabled else ACCOUNT_ENABLED,
            actor=principal.actor,
            account_id=account.account_id,
            operation="disable-account" if body.disabled else "enable-account",
            reason=body.reason,
        )
        change = projection.disable_account if body.disabled else projection.enable_account
        with _refused_for(service, principal, account, "disable-account" if body.disabled else "enable-account"):
            change(
                account.account_id,
                managed_by=AccountAuthority(principal.actor, principal.credential_id),
                now=now,
                event=event,
                secrets=secrets,
            )
    return read_account(service, name)


def delete_account(service: RunService, principal: Principal, name: str, reason: str | None) -> DeletedAccountResource:
    """Delete an account, and return the placeholder that its records display from now on.

    The store empties the name, the key and the password hash, deletes the tokens, the sessions
    and the failed sign-ins of the name, and writes the event, in one transaction. No run, audit
    event or configuration version changes, and a run in progress continues. An
    administrator may delete its own account: its next request is refused.

    Raises:
        ServiceAPIError: ``404 account-not-found``, for an unknown or already deleted account, or
            ``409 environment-managed-account``.
    """
    operation = "delete-account"
    _require_safe_reason(service, principal, operation, reason)
    account = _find_account(service, name)
    _manageable(service, principal, account, operation)
    if account.environment_managed:
        raise _environment_managed(account)
    now = service.accounts.now()
    event = account_event(
        ACCOUNT_DELETED,
        actor=principal.actor,
        account_id=account.account_id,
        operation=operation,
        reason=reason,
        created_at=now,
    )
    with _refused_for(service, principal, account, operation):
        deleted = service.accounts.projection.delete_account(
            account.account_id,
            event=event,
            managed_by=AccountAuthority(principal.actor, principal.credential_id),
            now=now,
            secrets=service.accounts.secrets,
        )
    if deleted is None:
        # Another request deleted the account after it was read.
        raise ServiceAPIError(404, "account-not-found", ACCOUNT_NOT_FOUND_MESSAGE)
    return DeletedAccountResource(placeholder=deleted_account_placeholder(deleted.short_id))


def list_account_tokens(service: RunService, principal: Principal, name: str) -> list[TokenResource]:
    """Return the API tokens of an account, oldest first, without any value.

    Raises:
        ServiceAPIError: ``404 account-not-found``.
    """
    account = _find_account(service, name)
    _manageable(service, principal, account, "list-account-tokens")
    return [token_resource(token) for token in service.accounts.projection.list_account_tokens(account.account_id)]


def delete_account_token(
    service: RunService, principal: Principal, name: str, token_id: str, reason: str | None
) -> None:
    """Delete one API token of an account; its value is refused afterwards.

    The account that the environment manages is refused before its token is looked for, as
    ``delete_own_token`` does: its one token is defined by the environment.

    Raises:
        ServiceAPIError: ``404 account-not-found``, ``409 environment-managed-account``, or
            ``404 token-not-found`` for a token that the account does not have.
    """
    operation = "delete-account-token"
    _require_safe_reason(service, principal, operation, reason)
    account = _find_account(service, name)
    _manageable(service, principal, account, operation)
    if account.environment_managed:
        raise _environment_managed(account, ADMIN_ACCOUNT_TOKEN_ENV)
    _delete_token(service, principal, account, token_id, operation=operation, reason=reason)


def _delete_token(
    service: RunService, principal: Principal, account: Account, token_id: str, *, operation: str, reason: str | None
) -> None:
    """Delete one API token of an account and write its event, or refuse with ``404 token-not-found``."""
    event = _event(
        service,
        ACCOUNT_TOKEN_DELETED,
        actor=principal.actor,
        account_id=account.account_id,
        operation=operation,
        reason=reason,
    )
    # PostgreSQL stores no NUL character in a text, so an identifier that holds one names no token.
    if "\x00" in token_id:
        raise ServiceAPIError(404, "token-not-found", TOKEN_NOT_FOUND_MESSAGE)
    with _refused_for(service, principal, account, operation):
        deleted = service.accounts.projection.delete_account_token(
            account.account_id,
            token_id,
            event=event,
            managed_by=AccountAuthority(principal.actor, principal.credential_id)
            if operation == "delete-account-token"
            else None,
            secrets=service.accounts.secrets,
        )
    if not deleted:
        raise ServiceAPIError(404, "token-not-found", TOKEN_NOT_FOUND_MESSAGE)


def set_account_password(
    service: RunService, principal: Principal, name: str, body: SetPasswordRequest, *, handoff: bool = False
) -> None:
    """Replace the password and end every session. Delegated resets and handoff also revoke tokens.

    Raises:
        ServiceAPIError: ``422 secret-parameter-refused`` for a reason, ``404 account-not-found``,
            ``409 environment-managed-account``, ``422 password-too-short``, ``password-too-long``
            or ``password-invalid``, ``503 sign-in-busy``.
    """
    operation = "handoff-account" if handoff else "set-account-password"
    _require_safe_reason(service, principal, operation, body.reason)
    account = _find_account(service, name)
    _manageable(service, principal, account, operation)
    if account.environment_managed:
        raise _environment_managed(account, ADMIN_ACCOUNT_PASSWORD_ENV)
    _require_new_password(body.new_password)
    if handoff and verify_account_password(account, body.new_password):
        raise ServiceAPIError(409, "handoff-password-unchanged", "handoff requires a new independent password")
    password_hash = _hash_new_password(body.new_password)
    # One transaction: the hash, the end of every session, the end of the refusal and the event.
    with _refused_for(service, principal, account, operation):
        replaced = service.accounts.projection.replace_account_password(
            account.account_id,
            managed_by=AccountAuthority(principal.actor, principal.credential_id),
            handoff=handoff,
            checked=account if handoff else None,
            password_hash=password_hash,
            event=_event(
                service,
                ACCOUNT_PASSWORD_SET,
                actor=principal.actor,
                account_id=account.account_id,
                operation=operation,
                reason=body.reason,
            ),
            clear_sign_in_name=account.name,
            now=service.accounts.now(),
            secrets=service.accounts.secrets,
        )
    if not replaced:
        # Another request deleted the account after it was read.
        raise ServiceAPIError(404, "account-not-found", ACCOUNT_NOT_FOUND_MESSAGE)


def unlock_account(service: RunService, principal: Principal, name: str, reason: str | None) -> None:
    """End the refusal of the sign-ins of an account, whether or not one is in force.

    Raises:
        ServiceAPIError: ``404 account-not-found``.
    """
    operation = "unlock-account"
    _require_safe_reason(service, principal, operation, reason)
    account = _find_account(service, name)
    _manageable(service, principal, account, operation)
    with _refused_for(service, principal, account, operation):
        service.accounts.projection.clear_sign_in_attempts(
            name,
            managed_target=(account.account_id, AccountAuthority(principal.actor, principal.credential_id)),
            event=_event(
                service,
                ACCOUNT_UNLOCKED,
                actor=principal.actor,
                account_id=account.account_id,
                operation=operation,
                reason=reason,
            ),
            secrets=service.accounts.secrets,
        )


def _refuse_current_password(service: RunService, principal: Principal) -> ServiceAPIError:
    """Record the refusal of a current password, without the name; return the error."""
    service.record_account_event(
        ACCOUNT_REFUSED,
        actor=principal.actor,
        account_id=principal.actor,
        operation="change-password",
        outcome="refused-current-password",
    )
    return ServiceAPIError(403, "current-password-refused", CURRENT_PASSWORD_REFUSED_MESSAGE)


def change_own_password(service: RunService, principal: Principal, body: ChangePasswordRequest) -> None:
    """Replace the caller's password: the other sessions end and the tokens stay.

    A wrong current password counts as a failed sign-in of the caller's name. While the name is
    refused, the current password is not checked.

    Raises:
        ServiceAPIError: ``422 secret-parameter-refused`` for a reason,
            ``409 environment-managed-account``, ``422 password-too-short``, ``password-too-long``
            or ``password-invalid``, ``403 current-password-refused``, ``503 sign-in-busy``.
    """
    operation = "change-password"
    _require_safe_reason(service, principal, operation, body.reason)
    account = _own_account(service, principal)
    name = account.name or ""
    if account.environment_managed:
        raise _environment_managed(account, ADMIN_ACCOUNT_PASSWORD_ENV)
    if sign_in_refused_until(service, name) is not None:
        raise _refuse_current_password(service, principal)
    _require_new_password(body.new_password)
    if not _is_checkable_password(body.current_password):
        # No account has this password: nothing is checked and nothing is counted, as at sign-in.
        raise _refuse_current_password(service, principal)
    # A name that became refused while the request waited gets the same answer, uncounted.
    if not _check_password_of_name(service, name, account, body.current_password):
        raise _refuse_current_password(service, principal)
    password_hash = _hash_new_password(body.new_password)
    # One transaction. A request made with an API token keeps no session.
    try:
        replaced = service.accounts.projection.replace_account_password(
            account.account_id,
            checked=account,
            password_hash=password_hash,
            event=_event(
                service,
                ACCOUNT_PASSWORD_CHANGED,
                actor=principal.actor,
                account_id=account.account_id,
                operation=operation,
                reason=body.reason,
            ),
            keep_session_id=principal.session_id if principal.kind == "session" else None,
            clear_sign_in_name=name,
            now=service.accounts.now(),
            secrets=service.accounts.secrets,
        )
    except AccountNotActiveError:
        raise _unauthenticated() from None
    if not replaced:
        # The account was deleted after the request was resolved.
        raise _unauthenticated()


def list_own_tokens(service: RunService, principal: Principal) -> list[TokenResource]:
    """Return the API tokens of the caller's account, oldest first; ``401`` after its deletion."""
    account_id = _own_account(service, principal).account_id
    return [token_resource(token) for token in service.accounts.projection.list_account_tokens(account_id)]


def create_own_token(service: RunService, principal: Principal, body: CreateTokenRequest) -> CreatedTokenResource:
    """Create an API token for the caller's account; the answer holds its value this once.

    Raises:
        ServiceAPIError: ``409 environment-managed-account``, ``422 expiry-in-the-past``,
            ``409 token-name-taken``, or ``422 secret-parameter-refused`` for a name or a reason
            that holds a secret or a token prefix.
    """
    operation = "create-token"
    _require_safe_reason(service, principal, operation, body.reason)
    if not service.accounts.accepts_free_text(body.name):
        raise _refuse_secret_text(service, principal, operation, "name")
    account = _own_account(service, principal)
    if account.environment_managed:
        raise _environment_managed(account, ADMIN_ACCOUNT_TOKEN_ENV)
    now = service.accounts.now()
    if body.expires_at is not None and body.expires_at <= now:
        raise ServiceAPIError(422, "expiry-in-the-past", EXPIRY_IN_THE_PAST_MESSAGE)
    value = credentials.new_api_token()
    try:
        # One transaction: the token is inserted only while the account is active, with its event.
        token = service.accounts.projection.create_account_token(
            account.account_id,
            name=body.name,
            digest=credentials.digest(value),
            issuing_credential=principal.credential_id,
            expires_at=body.expires_at,
            now=now,
            event=_event(
                service,
                ACCOUNT_TOKEN_CREATED,
                actor=principal.actor,
                account_id=account.account_id,
                operation=operation,
                reason=body.reason,
            ),
            secrets=service.accounts.secrets,
        )
    except AccountTokenNameTakenError:
        raise ServiceAPIError(409, "token-name-taken", TOKEN_NAME_TAKEN_MESSAGE) from None
    except AccountNotActiveError:
        # The account was disabled or deleted after the request was resolved.
        raise _unauthenticated() from None
    return CreatedTokenResource(**token_resource(token).model_dump(), token=value)


def delete_own_token(service: RunService, principal: Principal, token_id: str, reason: str | None) -> None:
    """Delete one API token of the caller's account; its value is refused afterwards.

    Raises:
        ServiceAPIError: ``409 environment-managed-account``, or ``404 token-not-found`` for a
            token that the caller's account does not have.
    """
    operation = "delete-token"
    _require_safe_reason(service, principal, operation, reason)
    account = _own_account(service, principal)
    if account.environment_managed:
        raise _environment_managed(account, ADMIN_ACCOUNT_TOKEN_ENV)
    _delete_token(service, principal, account, token_id, operation=operation, reason=reason)
