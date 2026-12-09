"""The adapter sources (spec 031, T161, FR-072, FR-072a, contracts/http-api.md and cli.md).

An adapter source is a name, an ``https://`` address and an optional access token. The token is
encrypted with the key of stored credentials and is in no answer, no CLI output, no log line, no
event and no row in plain text. A deletion is refused while a build job of the adapter source is
``waiting`` or ``building``. A change of the key covers the rows: a token written under the earlier
key is refused before any decryption, and setting it again under the new key works (critique E8).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")

from infrahub_sync.execution import redaction_scope
from infrahub_sync.service.adapter_access_actions import (
    AccessValueUndecryptableError,
    encrypt_value,
    source_binding,
    token_of,
)
from infrahub_sync.service.credential_crypto import CredentialCipher
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY
from tests.product_store.sample_adapters import SAMPLE_GIT_SOURCE, new_sample_version, sample_stored_source
from tests.service.adapter_access_api import Cli, admin_headers, build_access_api, store_dump

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

    from tests.service.account_api import AccountApi

PATH = "/adapter-sources"
ADDRESS = "https://github.com/opsmill/infrahub-sync.git"
PRIVATE = "https://git.example.com/network/adapters.git"
# Test values only; they reach no system.
TOKEN = "marker-source-token-6e1b0c9d4a7f2385"  # noqa: S105 - a test value, not a secret.
NEW_TOKEN = "marker-source-token-2d9f5a8e0c1b4776"  # noqa: S105 - a test value, not a secret.
CLI_TOKEN = "marker-source-token-a07c3e6b9d5f1248"  # noqa: S105 - a test value, not a secret.
MARKERS = (TOKEN, NEW_TOKEN, CLI_TOKEN)
OTHER_KEY = bytes(range(32, 64))
_CREATED = "infrahub_sync.adapter.source_created"
_TOKEN_CHANGED = "infrahub_sync.adapter.source_token_changed"  # noqa: S105 - an event type.
_DELETED = "infrahub_sync.adapter.source_deleted"
_REFUSED = "infrahub_sync.adapter.source_refused"


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_access_api(tmp_path, monkeypatch)


def _create(api: AccountApi, body: dict[str, Any], key: str = "create-1") -> Response:
    return api.client.post(PATH, headers=admin_headers(key), json=body)


def _set_token(api: AccountApi, name: str, token: str | None, key: str = "token-1") -> Response:
    return api.client.post(f"{PATH}/{name}/token", headers=admin_headers(key), json={"token": token})


def _delete(api: AccountApi, name: str, key: str = "delete-1") -> Response:
    return api.client.delete(f"{PATH}/{name}", headers=admin_headers(key))


def _error(response: Response) -> str:
    return response.json()["error"]["code"]


def _holds_a_marker(text: str) -> bool:
    return any(marker in text for marker in MARKERS)


def _events(api: AccountApi, event_type: str) -> list[Any]:
    return [event for event in api.events() if event.event_type == event_type]


def test_an_adapter_source_is_created_listed_and_viewed_with_whether_a_token_is_set(api: AccountApi) -> None:
    created = _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN})
    public = _create(api, {"name": "opsmill", "address": ADDRESS}, "create-2")

    assert (created.status_code, public.status_code) == (201, 201)
    assert {key: created.json()[key] for key in ("name", "address", "token_set", "created_by", "updated_by")} == {
        "name": "private",
        "address": PRIVATE,
        "token_set": True,
        "created_by": "admin",
        "updated_by": None,
    }
    listed = api.client.get(PATH, headers=admin_headers())
    assert [(item["name"], item["token_set"]) for item in listed.json()["items"]] == [
        ("opsmill", False),
        ("private", True),
    ]
    shown = api.client.get(f"{PATH}/private", headers=admin_headers())
    assert shown.json() == created.json()
    missing = api.client.get(f"{PATH}/missing", headers=admin_headers())
    assert (missing.status_code, _error(missing)) == (404, "adapter-source-not-found")


def test_no_token_is_in_an_answer_a_cli_output_a_log_line_an_event_or_a_row(
    api: AccountApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    cli = Cli(api, monkeypatch, tmp_path)
    answers = [
        _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN}),
        _set_token(api, "private", NEW_TOKEN),
        # Refused requests with a token: the refusal does not repeat it.
        _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN}, "create-2"),
        _create(api, {"name": "other", "address": "http://git.example.com/a.git", "token": TOKEN}, "create-3"),
        _set_token(api, "missing", NEW_TOKEN, "token-2"),
        api.client.get(PATH, headers=admin_headers()),
        api.client.get(f"{PATH}/private", headers=admin_headers()),
    ]
    cli("adapters", "sources", "create", "cli", "--address", ADDRESS, "--token-stdin", stdin=f"{CLI_TOKEN}\n")
    listed = cli("adapters", "sources", "list")
    shown = cli("adapters", "sources", "show", "cli", "--json")
    cli("adapters", "sources", "set-token", "cli", "--token-stdin", stdin=f"{CLI_TOKEN}-2\n")
    cli("adapters", "sources", "set-token", "cli", "--remove")
    cli("adapters", "sources", "delete", "cli", "--yes")

    assert [answer.status_code for answer in answers] == [201, 200, 409, 422, 404, 200, 200]
    assert "cli\thttps://github.com/opsmill/infrahub-sync.git\ttoken_set=true" in listed
    assert '"token_set": true' in shown
    assert not any(_holds_a_marker(answer.text) for answer in answers)
    assert not any(_holds_a_marker(output) for output in cli.outputs)
    assert not _holds_a_marker(caplog.text)
    assert not _holds_a_marker(repr(api.events()))
    dump = store_dump(tmp_path)
    assert not _holds_a_marker(dump)
    assert "token_ciphertext" in dump


@pytest.mark.parametrize(
    "address",
    [
        "http://git.example.com/a.git",
        "https://user:secret-in-address@git.example.com/a.git",
        "https://secret-in-address@git.example.com/a.git",
        "https://:secret-in-address@git.example.com/a.git",
        "https://oauth2:secret-in-address@git.example.com:8443/a.git",
        "https://git.example.com/a.git?token=secret-in-address",
        "https://git.example.com/a.git#secret-in-address",
        "ssh://git.example.com/a.git",
        "git@git.example.com:a.git",
    ],
)
def test_an_address_that_is_not_https_or_holds_a_user_a_query_or_a_fragment_is_refused(
    api: AccountApi, tmp_path: Path, address: str
) -> None:
    """An address with a user, a password, a query or a fragment is refused at creation, before any record."""
    response = _create(api, {"name": "private", "address": address})

    assert (response.status_code, _error(response)) == (422, "adapter-source-address-invalid")
    assert "secret-in-address" not in response.text
    assert "secret-in-address" not in repr(api.events())
    # No plain column, no build job record (`cause_address`) and no event of the store holds it.
    assert "secret-in-address" not in store_dump(tmp_path)
    assert api.client.get(PATH, headers=admin_headers()).json() == {"items": []}


def test_a_known_name_is_refused_and_the_address_never_changes(api: AccountApi) -> None:
    assert _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN}).status_code == 201

    again = _create(api, {"name": "private", "address": ADDRESS}, "create-2")
    changed = _set_token(api, "private", NEW_TOKEN)
    removed = _set_token(api, "private", None, "token-2")

    assert (again.status_code, _error(again)) == (409, "adapter-source-exists")
    assert (changed.json()["address"], changed.json()["token_set"], changed.json()["updated_by"]) == (
        PRIVATE,
        True,
        "admin",
    )
    assert (removed.json()["address"], removed.json()["token_set"]) == (PRIVATE, False)
    source = api.store.read_adapter_source("private")
    assert source is not None
    assert source.token is None


def test_each_change_writes_one_event_with_the_name_and_no_token(api: AccountApi) -> None:
    assert _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN}).status_code == 201
    assert _set_token(api, "private", NEW_TOKEN).status_code == 200
    assert _delete(api, "private").status_code == 204

    for event_type, operation in (
        (_CREATED, "adapter-source-create"),
        (_TOKEN_CHANGED, "adapter-source-set-token"),
        (_DELETED, "adapter-source-delete"),
    ):
        (event,) = _events(api, event_type)
        assert event.operation == operation
        assert event.actor == api.identifier("admin")
        assert [resource.id for resource in event.related if resource.kind == "adapter_source"] == ["private"]
        assert event.details is None


def test_a_deletion_is_not_refused_while_a_registered_version_uses_the_adapter_source(api: AccountApi) -> None:
    """FR-072, decision of T270: a version runs from its stored source, so the deletion is accepted.

    The version row keeps the name and the address of the adapter source. That the version still loads
    on a worker is tested in `test_adapter_install_adapter_source.py`.
    """
    assert _create(api, {"name": "acme", "address": PRIVATE, "token": TOKEN}).status_code == 201
    api.store.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=api.identifier("admin"),
        reason="install 1.0.0",
        source=SAMPLE_GIT_SOURCE,
    )

    deleted = _delete(api, "acme")

    assert deleted.status_code == 204, deleted.text
    assert api.store.read_adapter_source("acme") is None
    assert not _events(api, _REFUSED)
    assert len(_events(api, _DELETED)) == 1
    version = api.store.read_adapter_version("sample", "1.0.0")
    assert version is not None
    assert version.state == "registered"
    assert (version.adapter_source_name, version.adapter_source_address) == (
        "acme",
        "https://git.example.com/acme/adapters.git",
    )


def test_a_deletion_of_an_unknown_name_is_refused_and_a_repeat_answers_204(api: AccountApi) -> None:
    missing = _delete(api, "missing")
    assert _create(api, {"name": "private", "address": PRIVATE}).status_code == 201
    first = _delete(api, "private", "delete-2")
    again = _delete(api, "private", "delete-2")

    assert (missing.status_code, _error(missing)) == (404, "adapter-source-not-found")
    assert (first.status_code, again.status_code) == (204, 204)
    assert len(_events(api, _DELETED)) == 1


def test_an_account_that_is_not_an_administrator_is_refused_and_recorded(api: AccountApi) -> None:
    headers = api.token_headers("alice")

    read = api.client.get(PATH, headers=headers)
    created = api.client.post(
        PATH, headers={**headers, "Idempotency-Key": "k"}, json={"name": "private", "address": PRIVATE, "token": TOKEN}
    )

    assert [(response.status_code, _error(response)) for response in (read, created)] == [(403, "forbidden")] * 2
    assert sorted((event.operation, event.outcome) for event in _events(api, _REFUSED)) == [
        ("adapter-source-create", "refused-authorization"),
        ("adapter-source-read", "refused-authorization"),
    ]
    assert api.store.list_adapter_sources() == ()
    assert TOKEN not in repr(api.events())


def test_a_change_of_the_encryption_key_covers_the_tokens(api: AccountApi) -> None:
    """Critique E8: a token written under the earlier key is refused before any decryption."""
    assert _create(api, {"name": "private", "address": PRIVATE, "token": TOKEN}).status_code == 201
    source = api.store.read_adapter_source("private")
    assert source is not None
    earlier, other = CredentialCipher(TEST_ENCRYPTION_KEY), CredentialCipher(OTHER_KEY)

    with redaction_scope():
        assert token_of(earlier, source) == TOKEN
        with pytest.raises(AccessValueUndecryptableError) as refused:
            token_of(other, source)
    assert (refused.value.kind, refused.value.subject, refused.value.reason) == (
        "adapter-source",
        "private",
        "key-mismatch",
    )
    assert TOKEN not in str(refused.value)
    assert api.client.get(f"{PATH}/private", headers=admin_headers()).json()["token_set"] is True

    # An administrator sets the token again, under the new key.
    api.store.set_adapter_source_token(
        name="private",
        address=PRIVATE,
        token=encrypt_value(other, source_binding("private", PRIVATE), "token", TOKEN),
        actor=api.identifier("admin"),
    )
    again = api.store.read_adapter_source("private")
    assert again is not None
    assert again.token is not None
    assert again.token.key_id == other.key_id
    with redaction_scope():
        assert token_of(other, again) == TOKEN


def test_a_token_moved_to_another_adapter_source_does_not_decrypt(api: AccountApi) -> None:
    """The ciphertext is bound to the name and the address of its adapter source (FR-069)."""
    cipher = CredentialCipher(TEST_ENCRYPTION_KEY)
    api.store.create_adapter_source(
        name="private",
        address=PRIVATE,
        token=encrypt_value(cipher, source_binding("other", PRIVATE), "token", TOKEN),
        actor=api.identifier("admin"),
    )
    source = api.store.read_adapter_source("private")
    assert source is not None

    with redaction_scope(), pytest.raises(AccessValueUndecryptableError) as refused:
        token_of(cipher, source)

    assert refused.value.reason == "authentication-failed"


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception`, such as a cancellation or an interrupt."""


def test_a_stop_during_a_creation_releases_its_retry_key(api: AccountApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue 469: a receipt left in progress would answer the retry `409 idempotency-in-progress`."""
    real_create = api.store.create_adapter_source
    stops = [_Stopped()]

    def stopping_once(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the creation
        if stops:
            raise stops.pop()
        return real_create(*arguments, **keywords)

    monkeypatch.setattr(api.store, "create_adapter_source", stopping_once)
    body = {"name": "acme", "address": "https://git.example.com/acme/adapters.git"}

    with pytest.raises(_Stopped):
        _create(api, body, key="stopped")
    retried = _create(api, body, key="stopped")

    assert retried.status_code == 201, retried.text
