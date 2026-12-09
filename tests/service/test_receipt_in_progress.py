"""An install still in progress keeps its receipt until its claim is older than the reclaim age (spec 037, US3).

The first install request runs in a thread of the test, and its fetch waits on an event, so the
request holds its claim while a second request with the same key reaches the Sync API through the
HTTP API. These cases add what ``test_interrupted_adapter_install.py`` does not cover:

- ``test_interrupted_install_in_progress_keeps_its_protection`` sends the second request after the
  first one stopped, not while the first one is still running;
- ``test_interrupted_install_late_commit_after_a_reclaim_saves_nothing`` sends the second request
  from inside the fetch of the first, with a store that reclaims at once, not with the default age.

The store keeps the default reclaim age, ``MUTATION_RECEIPT_RECLAIM_AGE`` (15 minutes). The
projection reads the real time for a claim, so the test moves the claim time back in the database
instead of moving a clock: it writes ``updated_at`` of the receipt 16 minutes earlier. Nothing
sleeps; the threads wait on events with a time limit.

The repository and the package index are served by threads of the test, as in
``test_interrupted_adapter_install.py``. Nothing reaches another computer.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.product_store.store import MUTATION_RECEIPT_RECLAIM_AGE
from infrahub_sync.service import adapter_actions
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, marker_library_wheel
from tests.service.test_interrupted_adapter_install import _MARKER_PROJECT, TOKEN, _Site, _site

if TYPE_CHECKING:
    from collections.abc import Iterator

    from httpx import Response

pytestmark = [
    pytest.mark.skipif(GIT is None, reason="the Sync API reads an adapter source with the program git"),
    pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only"),
]

# How long a thread of the test waits for an event before the case fails; no case waits that long.
_WAIT_SECONDS = 60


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


@pytest.fixture(name="site")
def _default_age_site(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    git_server: GitServer,
) -> _Site:
    """The Sync API whose store keeps the default reclaim age of 15 minutes."""
    return _site(tmp_path, monkeypatch, authority, index, git_server, None)


class _HeldInstall:
    """The first install request, sent in a thread, whose fetch waits until the test releases it.

    Only the first fetch waits; a later request fetches at once.
    """

    def __init__(self, site: _Site, monkeypatch: pytest.MonkeyPatch) -> None:
        self.fetching = threading.Event()
        self.release = threading.Event()
        self.answer: list[Response] = []
        fetch = adapter_actions.fetch_and_check
        calls: list[int] = []

        def held_fetch(**arguments: Any) -> Any:  # noqa: ANN401 - the arguments of the fetch
            calls.append(1)
            if len(calls) == 1:
                self.fetching.set()
                assert self.release.wait(_WAIT_SECONDS), "the test did not release the fetch"
            return fetch(**arguments)

        monkeypatch.setattr(adapter_actions, "fetch_and_check", held_fetch)
        self._thread = threading.Thread(target=lambda: self.answer.append(site.install()), daemon=True)

    def start(self) -> None:
        """Send the first request and return once its fetch waits, with the receipt claimed."""
        self._thread.start()
        assert self.fetching.wait(_WAIT_SECONDS), "the first request did not reach its fetch"

    def finish(self) -> Response:
        """Let the fetch go on and return the answer to the first request."""
        self.release.set()
        self._thread.join(_WAIT_SECONDS)
        assert not self._thread.is_alive(), "the first request did not end"
        (answer,) = self.answer
        return answer


def _move_claim_back(site: _Site, tmp_path: Path, age: timedelta) -> None:
    """Write the claim time of the receipt ``age`` earlier than now, as if that time had passed."""
    receipt_id = site.receipt().receipt_id
    claimed = (datetime.now(UTC) - age).isoformat(timespec="microseconds")
    with closing(sqlite3.connect(tmp_path.resolve() / "sync" / "product-records.sqlite3")) as connection, connection:
        changed = connection.execute(
            "UPDATE mutation_receipts SET updated_at = ? WHERE receipt_id = ? AND state = 'processing'",
            (claimed, receipt_id),
        ).rowcount
    assert changed == 1


def _assert_in_progress(answer: Response, site: _Site) -> None:
    assert answer.status_code == 409, answer.text
    error = answer.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert error["mutation_id"] == site.receipt().receipt_id


def test_install_in_progress_answers_a_second_request_409_within_the_reclaim_age(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the fetch of the first request runs, a second request with the same key answers ``409``.

    The first request then finishes and installs: the refused second request did not take its claim.
    """
    first = _HeldInstall(site, monkeypatch)
    first.start()

    second = site.install()

    _assert_in_progress(second, site)
    assert site.receipt().state == "processing"
    assert site.api.store.read_adapter_version("marker", "1.0.0") is None
    answer = first.finish()
    assert answer.status_code == 201, answer.text
    assert site.receipt().state == "accepted"
    assert (site.installed_events(), site.history()) == (1, 1)


def test_install_in_progress_is_reclaimed_after_the_reclaim_age_and_its_late_commit_fails(
    site: _Site, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Once the claim of the first request is older than 15 minutes, a second request runs and installs.

    The first request then reaches its transaction with a claim it no longer holds: it answers
    ``409 idempotency-in-progress`` and saves nothing, so one install is saved.
    """
    first = _HeldInstall(site, monkeypatch)
    first.start()
    _assert_in_progress(site.install(), site)
    _move_claim_back(site, tmp_path, MUTATION_RECEIPT_RECLAIM_AGE + timedelta(minutes=1))

    second = site.install()

    assert second.status_code == 201, second.text
    late = first.finish()
    _assert_in_progress(late, site)
    receipt = site.receipt()
    assert (receipt.state, receipt.response_status) == ("accepted", 201)
    assert receipt.response_body == second.json()
    assert (site.installed_events(), site.history()) == (1, 1)
