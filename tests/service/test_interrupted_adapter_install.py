"""The install of an adapter version that stops in the middle, then is sent again with the same key (spec 037, US2).

One case for each stop point of ``quickstart.md`` section 1, and the install with ``check``. A stop is a
``ProcessStop`` raised from a patched call: it passes every ``except Exception`` of the service, as the
end of the process does, so no handler releases the receipt. The request is sent inside
``killed_process``, because a killed process runs no ``finally`` either.

The repository is served over HTTPS by ``git http-backend`` in a thread of the test, and the sync configuration
index by a thread of the test, as in ``test_adapter_install_adapter_source.py``. Nothing reaches
another computer.

The projection reads the real time for a claim, so a case cannot move a clock past the reclaim age. The
cases that retry after the reclaim age build the store with a reclaim age of zero; the case of a request
in progress keeps the default age of 15 minutes.
"""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.product_store import MutationReceipt, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from infrahub_sync.service import adapter_actions
from infrahub_sync.service.events import ADAPTER_INSTALLED
from infrahub_sync.service.settings import RUNTIME_INDEX_URL_ENV
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, marker_library_wheel
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY
from tests.product_store.receipt_helpers import ProcessStop, killed_process, lookup_before_the_commit
from tests.service.account_api import AccountApi, build_account_api
from tests.service.adapter_access_api import admin_headers

if TYPE_CHECKING:
    from collections.abc import Iterator

    from httpx import Response

pytestmark = [
    pytest.mark.skipif(GIT is None, reason="the Sync API reads an adapter source with the program git"),
    pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only"),
]

PATH = "/adapters/install/adapter-source"
# A test value only; it reaches no system.
TOKEN = "marker-git-token-7d2e4a1c9b3f5086"  # noqa: S105 - a test value, not a secret.
_KEY = "adapter-install-interrupted"
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="index")
def _index(authority: TestAuthority, tmp_path: Path) -> Iterator[PackageIndexServer]:
    with PackageIndexServer(authority) as server:
        server.add(marker_library_wheel(tmp_path / "wheels"))
        yield server


@pytest.fixture(name="git_server")
def _git_server(authority: TestAuthority, tmp_path: Path) -> Iterator[GitServer]:
    """The repository with the marker project at ``v1.0.0``, served with ``TOKEN``."""
    repository = TestRepository(tmp_path / "repositories")
    files = {f"adapters/marker/{path}": content for path, content in project_files(_MARKER_PROJECT).items()}
    repository.commit(files)
    repository.tag("v1.0.0")
    with GitServer(authority, repository.root, token=TOKEN) as server:
        yield server


class _Site:
    """The Sync API of one case, with the adapter source ``acme``, and the receipt that the install reserved."""

    def __init__(self, api: AccountApi, monkeypatch: pytest.MonkeyPatch) -> None:
        self.api = api
        self.reserved: MutationReceipt | None = None
        reserve = api.store.reserve_mutation

        def recording_reserve(receipt: MutationReceipt, **arguments: Any) -> tuple[MutationReceipt, bool]:  # noqa: ANN401
            stored, created = reserve(receipt, **arguments)
            self.reserved = stored
            return stored, created

        monkeypatch.setattr(api.store, "reserve_mutation", recording_reserve)

    def install(self, **fields: Any) -> Response:  # noqa: ANN401 - fields of the body
        body = {"adapter_source": "acme", "reference": "v1.0.0", "directory": "adapters/marker", **fields}
        return self.api.client.post(PATH, headers=admin_headers(_KEY), json=body)

    def receipt(self) -> MutationReceipt:
        """Return the receipt as the store holds it now."""
        assert self.reserved is not None
        found = self.api.store.lookup_mutation(self.reserved.actor, self.reserved.key_digest).value
        assert found is not None
        return found

    def installed_events(self) -> int:
        return sum(1 for event in self.api.events() if event.event_type == ADAPTER_INSTALLED)

    def history(self) -> int:
        return len(self.api.store.read_adapter_history("marker").items)


def _site(  # noqa: PLR0913, PLR0917 - local service fixtures
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    git_server: GitServer,
    reclaim_age: timedelta | None,
) -> _Site:
    """Return the Sync API over a SQLite store, with ``reclaim_age`` or the default reclaim age."""
    root = tmp_path.resolve() / "sync"
    root.mkdir(parents=True, exist_ok=True)
    # The Sync API reads its package indexes and its certificates when it starts (T239).
    monkeypatch.setenv("SSL_CERT_FILE", str(authority.bundle(root / "bundle.pem")))
    monkeypatch.setenv(RUNTIME_INDEX_URL_ENV, index.address)
    records = (
        SQLiteRunStore(root / "product-records.sqlite3")
        if reclaim_age is None
        else SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=reclaim_age)
    )
    projection = ProductProjection(records, FileArtifactStore(root / "artifacts"))
    api = build_account_api(root, monkeypatch, credential_key=TEST_ENCRYPTION_KEY, projection=projection)
    created = api.client.post(
        "/adapter-sources",
        headers=admin_headers("source-acme"),
        json={"name": "acme", "address": git_server.address(), "token": TOKEN},
    )
    assert created.status_code == 201, created.text
    return _Site(api, monkeypatch)


@pytest.fixture(name="site")
def _reclaiming_site(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    git_server: GitServer,
) -> _Site:
    """The Sync API whose store reclaims a receipt at once."""
    return _site(tmp_path, monkeypatch, authority, index, git_server, timedelta(0))


def _stop_on_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    def stop(**_arguments: Any) -> Any:  # noqa: ANN401 - the arguments of the fetch
        raise ProcessStop

    monkeypatch.setattr(adapter_actions, "fetch_and_check", stop)


def test_interrupted_install_after_the_commit_returns_the_stored_answer(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops after the commit, before the HTTP answer: the retry returns the stored ``201``.

    The receipt is reclaimed at once, so the case fails when the answer is not stored with the install:
    the retry would install again and answer ``200`` with the outcome ``unchanged``.
    """
    store = site.api.store
    install = store.install_adapter_version
    written: list[Any] = []

    def install_then_stop(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        written.append(install(*arguments, **keywords))
        raise ProcessStop

    monkeypatch.setattr(store, "install_adapter_version", install_then_stop)
    with killed_process(store), pytest.raises(ProcessStop):
        site.install()
    monkeypatch.setattr(store, "install_adapter_version", install)
    assert site.receipt().state == "accepted"

    retry = site.install()

    assert retry.status_code == 201, retry.text
    assert retry.json() == adapter_actions.install_result(written[0])["body"]
    assert retry.json() == site.receipt().response_body
    assert (site.installed_events(), site.history()) == (1, 1)


def test_retry_that_finds_the_install_accepted_only_at_the_reservation_returns_the_stored_answer(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first attempt commits between the retry's lookup and its reservation: the retry replays, not 409.

    The receipt is reclaimed at once, so the case also fails when the retry installs again.
    """
    first = site.install()
    assert first.status_code == 201, first.text
    stored = site.receipt()

    def no_fetch(**_arguments: Any) -> Any:  # noqa: ANN401 - the arguments of the fetch
        raise AssertionError

    monkeypatch.setattr(adapter_actions, "fetch_and_check", no_fetch)
    with lookup_before_the_commit(site.api.store) as seen:
        retry = site.install()

    assert seen == ["accepted"]
    assert (retry.status_code, retry.json()) == (first.status_code, first.json()), retry.text
    assert site.receipt() == stored
    assert (site.installed_events(), site.history()) == (1, 1)


def test_interrupted_install_inside_the_transaction_runs_again_after_the_reclaim_age(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops inside the transaction, after the change: nothing is saved and the retry installs."""
    built = adapter_actions._installed_event

    def stopping_event(*_arguments: Any) -> Any:  # noqa: ANN401
        def build(_action: Any) -> Any:  # noqa: ANN401
            raise ProcessStop

        return build

    monkeypatch.setattr(adapter_actions, "_installed_event", stopping_event)
    with killed_process(site.api.store), pytest.raises(ProcessStop):
        site.install()
    assert site.receipt().state == "processing"
    assert site.api.store.read_adapter_version("marker", "1.0.0") is None
    monkeypatch.setattr(adapter_actions, "_installed_event", built)

    retry = site.install()

    assert retry.status_code == 201, retry.text
    assert retry.json()["adapter"]["name"] == "marker"
    assert site.receipt().state == "accepted"
    assert (site.installed_events(), site.history()) == (1, 1)


def test_interrupted_install_before_the_change_runs_again_after_the_reclaim_age(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops after the claim, during the fetch: the retry installs as a first attempt."""
    fetch = adapter_actions.fetch_and_check
    _stop_on_fetch(monkeypatch)
    with killed_process(site.api.store), pytest.raises(ProcessStop):
        site.install()
    assert site.receipt().state == "processing"
    monkeypatch.setattr(adapter_actions, "fetch_and_check", fetch)

    retry = site.install()

    assert retry.status_code == 201, retry.text
    assert site.receipt().state == "accepted"
    assert (site.installed_events(), site.history()) == (1, 1)


def test_interrupted_install_late_commit_after_a_reclaim_saves_nothing(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first attempt is reclaimed during its fetch, then reaches its transaction: it answers ``409``."""
    fetch = adapter_actions.fetch_and_check
    second: list[Response] = []

    def fetch_then_retry(**arguments: Any) -> Any:  # noqa: ANN401 - the arguments of the fetch
        fetched = fetch(**arguments)
        if not second:
            monkeypatch.setattr(adapter_actions, "fetch_and_check", fetch)
            second.append(site.install())
        return fetched

    monkeypatch.setattr(adapter_actions, "fetch_and_check", fetch_then_retry)

    first = site.install()

    assert second[0].status_code == 201, second[0].text
    assert first.status_code == 409, first.text
    error = first.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    receipt = site.receipt()
    assert error["mutation_id"] == receipt.receipt_id
    assert (receipt.state, receipt.response_status) == ("accepted", 201)
    assert receipt.response_body == second[0].json()
    assert (site.installed_events(), site.history()) == (1, 1)


def test_interrupted_install_in_progress_keeps_its_protection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    git_server: GitServer,
) -> None:
    """Within the default reclaim age, a receipt left ``processing`` answers ``409 idempotency-in-progress``."""
    site = _site(tmp_path, monkeypatch, authority, index, git_server, None)
    fetch = adapter_actions.fetch_and_check
    _stop_on_fetch(monkeypatch)
    with killed_process(site.api.store), pytest.raises(ProcessStop):
        site.install()
    monkeypatch.setattr(adapter_actions, "fetch_and_check", fetch)

    retry = site.install()

    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "idempotency-in-progress"
    assert site.api.store.read_adapter_version("marker", "1.0.0") is None


def test_interrupted_check_before_its_answer_runs_the_check_again_after_the_reclaim_age(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``check`` changes nothing and stores its answer with ``complete_mutation``, with the claim time.

    A stop before that call leaves the receipt ``processing``; a reclaim runs the check again.
    """
    store = site.api.store
    complete = store.complete_mutation
    claims: list[str | None] = []

    def stopping_complete(*_arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        claims.append(keywords.get("claimed_at"))
        raise ProcessStop

    monkeypatch.setattr(store, "complete_mutation", stopping_complete)
    with killed_process(store), pytest.raises(ProcessStop):
        site.install(check=True)
    monkeypatch.setattr(store, "complete_mutation", complete)
    assert site.receipt().state == "processing"
    (claimed_at,) = claims
    assert claimed_at is not None, "the check stores its answer only while it holds its claim"

    retry = site.install(check=True)

    assert retry.status_code == 200, retry.text
    assert retry.json()["check"] is True
    assert site.receipt().state == "accepted"
    assert site.api.store.read_adapter_version("marker", "1.0.0") is None
    assert site.installed_events() == 0
