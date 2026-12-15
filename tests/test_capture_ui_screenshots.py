"""Regression coverage for updating the web interface guide images."""

import json
import os
from http import HTTPStatus
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

pytest.importorskip("playwright.sync_api", reason="needs the screenshots extra")


from scripts import capture_ui_screenshots


def test_unmodeled_request_preserves_published_screenshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed update preserves previously published PNGs and creates no new ones."""
    published = tmp_path / "configurations.png"
    published.write_bytes(b"previous image")
    page = Mock()
    sample_api = capture_ui_screenshots.SampleAPI()
    monkeypatch.setattr(capture_ui_screenshots, "OUTPUT", tmp_path)
    monkeypatch.setattr(capture_ui_screenshots, "expect", Mock())
    monkeypatch.setattr(capture_ui_screenshots, "SampleAPI", lambda: sample_api)

    def screenshot(*, path: str | None = None, **_options: object) -> bytes:
        if path is not None:
            Path(path).write_bytes(b"new image")
        sample_api.unhandled.append("GET /api/unmodeled")
        return b"new image"

    page.screenshot.side_effect = screenshot
    with pytest.raises(RuntimeError, match="GET /api/unmodeled"):
        capture_ui_screenshots._check_and_save(page, "http://localhost", update=True)

    assert list(tmp_path.iterdir()) == [published]
    assert published.read_bytes() == b"previous image"


@pytest.mark.skipif(os.name != "posix", reason="the Vite test executable uses a POSIX shebang")
def test_capture_reports_vite_startup_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed frontend process reports its output from both streams and its exit status."""
    vite = tmp_path / "node_modules/.bin/vite"
    vite.parent.mkdir(parents=True)
    vite.write_text("#!/bin/sh\necho 'Loading frontend'\necho 'Cannot load Vite config' >&2\nexit 3\n")
    vite.chmod(0o700)
    monkeypatch.setattr(capture_ui_screenshots, "FRONTEND", tmp_path)

    with pytest.raises(RuntimeError, match=r"Vite exited with status 3\nLoading frontend\nCannot load Vite config"):
        capture_ui_screenshots.capture()


def _answer(
    sample_api: capture_ui_screenshots.SampleAPI, method: str, url: str, body: object = None
) -> tuple[int, Any]:
    """Send one request to the sample API and return the status and the JSON it answered."""
    route = Mock()
    route.request.method = method
    route.request.url = f"http://localhost{url}"
    route.request.post_data_json = body
    sample_api.respond(route)
    answer = route.fulfill.call_args.kwargs
    return answer["status"], json.loads(answer["body"])


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", "/api/runs"),
        ("POST", "/api/runs/run-0108/apply"),
        ("POST", "/api/schedules"),
        ("DELETE", "/api/credentials/infrahub-token"),
    ],
)
def test_sample_api_records_requests_that_would_change_data(method: str, url: str) -> None:
    """A request that would change data is answered 404 and recorded, so the capture fails."""
    sample_api = capture_ui_screenshots.SampleAPI()

    status, _body = _answer(sample_api, method, url, {})

    assert status == HTTPStatus.NOT_FOUND
    assert sample_api.unhandled == [f"{method} {url.removeprefix('/api')}"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("config_id=netbox-inventory&registry_version=3", ["run-0108", "run-0105", "run-0102"]),
        ("config_id=netbox-inventory&registry_version=2", ["run-0101"]),
        ("schedule_id=sch-netbox-monthly", ["run-0101"]),
        ("config_id=peering-manager", ["run-0104"]),
        ("config_id=slurpit-devices", ["run-0109"]),
    ],
)
def test_sample_api_filters_runs(query: str, expected: list[str]) -> None:
    """The runs list honors the configuration, version and schedule filters."""
    sample_api = capture_ui_screenshots.SampleAPI()

    status, body = _answer(sample_api, "GET", f"/api/runs?{query}&limit=200")

    assert status == HTTPStatus.OK
    assert [run["run_id"] for run in body["items"]] == expected


def test_sample_api_pages_a_stage_log() -> None:
    """The log of a stage is paged by offset and limit, and the last page ends the paging."""
    sample_api = capture_ui_screenshots.SampleAPI()

    _status, first = _answer(sample_api, "GET", "/api/runs/run-0108/logs?stage=plan&limit=5&offset=0")
    _status, last = _answer(sample_api, "GET", "/api/runs/run-0108/logs?stage=plan&limit=5&offset=5")
    _status, other = _answer(sample_api, "GET", "/api/runs/run-0108/logs?stage=apply&limit=5&offset=0")

    assert (len(first["items"]), first["has_more"]) == (5, True)
    assert (len(last["items"]), last["has_more"]) == (3, False)
    assert (other["items"], other["has_more"]) == ([], False)


def test_sample_api_answers_next_starts_after_the_frozen_clock() -> None:
    """The next starts of a daily cadence follow the frozen clock in the schedule's time zone."""
    sample_api = capture_ui_screenshots.SampleAPI()

    status, body = _answer(
        sample_api,
        "POST",
        "/api/schedules/next-starts",
        {"cron": "30 3 * * *", "timezone": "Europe/Paris", "count": 2},
    )

    assert status == HTTPStatus.OK
    assert body["starts"] == ["2026-11-29T02:30:00Z", "2026-11-30T02:30:00Z"]


def test_sample_api_checks_a_dropped_configuration_file() -> None:
    """The check of a dropped file returns the file's content, valid against the destination."""
    sample_api = capture_ui_screenshots.SampleAPI()
    document = capture_ui_screenshots.CONFIGURATION_FILE.read_text()

    status, body = _answer(sample_api, "POST", "/api/configs/validate?branch=main", {"document": document})

    assert status == HTTPStatus.OK
    assert body["declared_content"]["configuration"]["name"] == "NetBox sites"
    assert (body["destination_read"], body["findings"]) == ("read", [])
