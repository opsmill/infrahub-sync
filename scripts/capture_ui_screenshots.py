"""Check and optionally regenerate the web interface documentation screenshots.

The browser uses the real Vite frontend with deterministic, illustrative API replies.
Set UPDATE_DOCS_SCREENSHOTS=1 to write the images after all pages pass.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess  # noqa: S404 - launches the checked-in Vite executable without a shell
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import yaml

# TODO(OpsMill): Type-check optional screenshot imports when lint installs Playwright.  # noqa: FIX002
# https://github.com/opsmill/infrahub-sync/issues/459
from playwright.sync_api import (  # ty: ignore[unresolved-import] - optional screenshots extra
    Page,
    Route,
    ViewportSize,
    expect,
    sync_playwright,
)

from infrahub_sync.account_roles import Permission, Role
from infrahub_sync.configuration.models import SyncConfiguration

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
OUTPUT = ROOT / "docs/docs/media/web-interface"
FIXTURES = ROOT / "scripts/ui_screenshot_fixtures.json"
CONFIGURATION_FILE = ROOT / "scripts/ui_screenshot_configuration.yml"
VIEWPORT: ViewportSize = {"width": 1200, "height": 765}
TALL_VIEWPORT: ViewportSize = {"width": 1200, "height": 1500}
FROZEN_TIME = datetime(2026, 11, 28, 21, 15, tzinfo=UTC)
# The next-starts search window of the Sync API (NEXT_STARTS_SEARCH_WINDOW in infrahub_sync/service/schedules.py).
NEXT_STARTS_SEARCH_WINDOW = timedelta(days=5 * 366)
SCREENSHOT_STYLE = 'button[aria-label="Open TanStack Devtools"] { display: none !important; }'
DETAIL_PARTS = 3
NESTED_PARTS = 4
VERSION_PARTS = 5
HTTP_OK = 200


def _plan(run: dict[str, Any]) -> dict[str, Any]:
    """Build the saved plan of a run, with the counts that the run's summary lists."""
    by_action: dict[str, int] = run["summary"]["by_action"]
    kind = "InfraTenant" if run["config_id"] == "aci-fabric" else "InfraDevice"
    noun = kind.removeprefix("Infra").lower()
    operations: list[dict[str, Any]] = []
    for action, count in by_action.items():
        for number in range(1, count + 1):
            name = f"{action}-{noun}-{number:02d}"
            operations.append(
                {
                    "operation_id": f"{action}-{number:02d}",
                    "action": action,
                    "kind": kind,
                    "identity": {"name": name},
                    "tier": 0,
                    "payload": {"name": name, "status": "active"},
                    "relationships": [],
                }
            )
    return {
        "run_id": run["run_id"],
        "checksum": "a1b2c3d4e5f6",
        "checksum_ok": True,
        "verification_notes": [],
        "summary": {
            "by_action": by_action,
            "by_kind": {kind: len(operations)},
            "total": len(operations),
            "delete_operations_computed": True,
            "deletes_not_executed": by_action.get("delete", 0),
            "left_out": 0,
            "left_out_with_problem": 0,
            "left_out_dependent": 0,
            "problems": 0,
            "kept": 0,
            "dropdown_values_checked": True,
        },
        "operations": operations,
        "destination_branch": run["destination_branch"],
        "schema_fingerprint": "illustrative-schema",
    }


def _first(query: dict[str, list[str]], name: str) -> str | None:
    """Return the first value of a query parameter, or None when the request has none."""
    values = query.get(name)
    return values[0] if values else None


def _matches(item: dict[str, Any], query: dict[str, list[str]], *fields: str) -> bool:
    """Whether an item has the value of every listed filter that the request sets."""
    return all(_first(query, name) in {None, str(item.get(name))} for name in fields)


def _cron_field_matches(expression: str, value: int) -> bool:
    """Whether one field of a cron expression (`*`, `5`, `1-5`, `*/15`, or a list of them) matches a value."""
    for part in expression.split(","):
        base, _slash, step = part.partition("/")
        if base == "*":
            low, high = 0, value
        elif "-" in base:
            low, high = (int(bound) for bound in base.split("-", 1))
        else:
            low = high = int(base)
        if low <= value <= high and (value - low) % int(step or 1) == 0:
            return True
    return False


def _next_starts(cron: str, timezone: str, count: int) -> list[str]:
    """List the next starts of a five-field cron expression after the frozen clock, in UTC.

    Raises:
        ValueError: The expression does not have five fields, or a field is not a number, a range,
            a step or `*`.
    """
    minute, hour, day, month, weekday = cron.split()
    moment = FROZEN_TIME.astimezone(ZoneInfo(timezone)).replace(second=0, microsecond=0)
    limit = moment + NEXT_STARTS_SEARCH_WINDOW
    starts: list[str] = []
    while len(starts) < count and moment < limit:
        moment += timedelta(minutes=1)
        fields = (
            (minute, moment.minute),
            (hour, moment.hour),
            (day, moment.day),
            (month, moment.month),
            (weekday, (moment.weekday() + 1) % 7),
        )
        if all(starmap(_cron_field_matches, fields)):
            starts.append(moment.astimezone(UTC).isoformat().replace("+00:00", "Z"))
    return starts


class SampleAPI:
    """Serve a fixed, secret-free API model to the screenshot browser.

    It answers the reads of the web interface and the three requests that write nothing: sign-in, the
    check of a configuration file and the next starts of a cadence. Any other request, including
    every request that would change data, is recorded as unmodeled so that the capture fails.
    """

    def __init__(self) -> None:
        self.data: dict[str, Any] = json.loads(FIXTURES.read_text())
        self.configs: list[dict[str, Any]] = self.data["configs"]
        self.runs: list[dict[str, Any]] = self.data["runs"]
        self.schedules: list[dict[str, Any]] = self.data["schedules"]
        self.unhandled: list[str] = []
        self.started = time.monotonic()
        self.lists: dict[str, Callable[[dict[str, list[str]]], Any]] = {
            "/me": lambda _query: self._me(),
            "/version": lambda _query: {
                "server_version": "3.0.0a6",
                "api_versions": ["3"],
                "stability": "alpha",
                "sdk_version": "1.24.0",
            },
            "/health": lambda _query: self._health(),
            "/configs": lambda query: self._page(self.configs, query, "name"),
            "/runs": lambda query: self._page(self.runs, query, "config_id", "registry_version", "schedule_id"),
            "/schedules": lambda query: self._page(self.schedules, query, "config_id", "state"),
            "/events": self._events,
            "/credentials": lambda _query: {"items": self.data["credentials"], "next_offset": None},
            "/accounts": self._accounts,
            "/role-requests": lambda _query: {"items": self.data.get("role_requests", []), "next_cursor": None},
            "/me/tokens": lambda _query: self.data["tokens"]["Benito"],
            "/adapters": lambda _query: {"items": self.data["adapters"], "next_cursor": None},
            "/adapter-sources": lambda _query: {"items": self.data["adapter_sources"]},
        }

    def respond(self, route: Route) -> None:
        """Fulfill one frontend API request without reaching a service."""
        request = route.request
        parsed = urlsplit(request.url)
        if not parsed.path.startswith("/api/"):
            route.continue_()
            return
        path = parsed.path.removeprefix("/api")
        query = parse_qs(parsed.query)
        data: Any = None

        if request.method == "POST":
            data = self._post(path, request.post_data_json)
        elif request.method == "GET":
            data = self._get(path, query)

        if data is None:
            self.unhandled.append(f"{request.method} {path}")
            route.fulfill(
                status=404,
                content_type="application/json",
                body=json.dumps({"error": {"code": "not-found", "message": "Sample route unavailable", "status": 404}}),
            )
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    def _post(self, path: str, body: Any) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Answer the POST requests that write nothing; any other POST stays unmodeled."""
        if path == "/auth/sign-in":
            return {"token": "illustrative-session", "account": self.data["accounts"][1], "idle_seconds": 3600}
        if path == "/configs/validate":
            return self._check(body)
        if path == "/schedules/next-starts":
            return self._schedule_starts(body)
        if path == "/adapters/install/adapter-source":
            return self._install_check(body)
        return None

    @staticmethod
    def _install_check(body: Any) -> dict[str, Any] | None:  # noqa: ANN401 - request JSON
        """Answer the check of an install from an adapter source; an install itself stays unmodeled."""
        if not isinstance(body, dict) or body.get("check") is not True:
            return None
        # The answer names netbox 1.1.0, the version of the tag `netbox/v1.1.0` that the capture types.
        return {
            "adapter": {"name": "netbox", "version": "1.1.0", "sha256": None},
            "previous_version": "1.1.0",
            "check": True,
            "history_id": None,
            "configurations_not_valid": [],
            "summary": {"validated": 1, "not_valid": 0},
            "libraries_checked": True,
        }

    @staticmethod
    def _schedule_starts(body: Any) -> dict[str, Any] | None:  # noqa: ANN401 - request JSON
        """Answer the next starts of the cadence typed in the schedule form."""
        try:
            starts = _next_starts(body["cron"], body["timezone"], int(body.get("count") or 5))
        except (KeyError, TypeError, ValueError):
            return None
        searched_until = (FROZEN_TIME + NEXT_STARTS_SEARCH_WINDOW).isoformat().replace("+00:00", "Z")
        return {"cron": body["cron"], "timezone": body["timezone"], "starts": starts, "searched_until": searched_until}

    def _get(self, path: str, query: dict[str, list[str]]) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return the relevant fixed response for a GET request."""
        if path in self.lists:
            return self.lists[path](query)
        parts = path.split("/")
        nested = {
            "runs": self._run,
            "configs": self._config,
            "schedules": self._schedule,
            "accounts": self._account,
        }.get(parts[1])
        return None if nested is None else nested(parts, query)

    @staticmethod
    def _me() -> dict[str, Any]:
        """An administrator holds every role and permission; read them from the service's own lists."""
        return {
            "actor": "Benito",
            "administrator": True,
            "roles": sorted(role.value for role in Role),
            "handoff_required_for": [],
            "permissions": sorted(permission.value for permission in Permission),
        }

    def _health(self) -> dict[str, Any]:
        """Return the health report, checked now, with a worker whose last heartbeat came seconds ago.

        The browser clock starts at the frozen time when the capture starts, so the report is stamped
        with the frozen time plus the time the capture has run.
        """
        now = FROZEN_TIME + timedelta(seconds=time.monotonic() - self.started)
        health = json.loads(json.dumps(self.data["health"]))
        health["timestamp"] = now.isoformat().replace("+00:00", "Z")
        for worker in health["workers"]["items"]:
            worker["last_heartbeat"] = (now - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        return health

    @staticmethod
    def _page(items: list[dict[str, Any]], query: dict[str, list[str]], *fields: str) -> dict[str, Any]:
        """Return one page of the items that match the filters of the request."""
        return {"items": [item for item in items if _matches(item, query, *fields)], "next_cursor": None}

    def _accounts(self, query: dict[str, list[str]]) -> list[dict[str, Any]]:
        """List the accounts in the requested state."""
        state = _first(query, "state") or "all"
        return [
            account
            for account in self.data["accounts"]
            if state == "all" or (state == "disabled") == account["disabled"]
        ]

    def _events(self, query: dict[str, list[str]]) -> dict[str, Any]:
        """Return the events related to the requested resource, newest first unless asked otherwise."""
        related = set(query.get("related", []))
        items = [
            event
            for event in self.data["events"]
            if not related or related & {f"{item['kind']}:{item['id']}" for item in event["related"]}
        ]
        if _first(query, "order") == "asc":
            items.reverse()
        return {"items": items, "limit": int(_first(query, "limit") or 50), "offset": 0, "has_more": False}

    @staticmethod
    def _check(body: Any) -> dict[str, Any] | None:  # noqa: ANN401 - request JSON
        """Answer the check of a dropped configuration file as valid against the destination.

        The checksum and the declared content come from the sync configuration model, as the Sync
        API computes them, so they match what a registration would store.
        """
        document = body.get("document") if isinstance(body, dict) else None
        if not isinstance(document, str):
            return None
        configuration = SyncConfiguration.model_validate(yaml.safe_load(document))
        return {
            "configuration_checksum": configuration.checksum(),
            "declared_content": configuration.declared_content(),
            "destination_read": "read",
            "destination_schema_fingerprint": "illustrative-schema",
            "findings": [],
            "offset": 0,
            "limit": 100,
            "total_findings": 0,
            "next_offset": None,
        }

    def _run(self, parts: list[str], query: dict[str, list[str]]) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return run detail, the saved plan of a run or the log of one of its stages."""
        run = next((item for item in self.runs if item["run_id"] == parts[2]), None)
        if run is None:
            return None
        if len(parts) == NESTED_PARTS and parts[3] == "plan":
            return _plan(run) if run["artifact_refs"] else None
        if len(parts) == NESTED_PARTS and parts[3] == "logs":
            return self._log(run, query)
        if len(parts) != DETAIL_PARTS:
            return None
        credentials_used = (
            [
                {"stage": "plan", "block": "source", "name": "netbox-token", "revision": 1},
                {"stage": "plan", "block": "destination", "name": "infrahub-token", "revision": 2},
            ]
            if run["run_id"] == "run-0108"
            else []
        )
        return {
            "run": run,
            "orchestration": self.data["orchestration"].get(run["run_id"], []),
            "apply_progress": self.data["apply_progress"].get(run["run_id"]),
            "resumes": [],
            "credentials_used": credentials_used,
            "automatic_resumes": [],
            "automatic_resume_count": 0,
        }

    def _log(self, run: dict[str, Any], query: dict[str, list[str]]) -> dict[str, Any]:
        """Return one page of the log lines of a run's stage."""
        lines = [line for line in self.data["run_logs"].get(run["run_id"], []) if _matches(line, query, "stage")]
        offset = int(_first(query, "offset") or 0)
        limit = int(_first(query, "limit") or 500)
        return {
            "run_id": run["run_id"],
            "items": lines[offset : offset + limit],
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < len(lines),
            "run_phase": run["phase"],
        }

    def _config(self, parts: list[str], _query: dict[str, list[str]]) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return configuration detail and its registered versions."""
        config = next((item for item in self.configs if item["config_id"] == parts[2]), None)
        if config is None:
            return None
        if len(parts) == DETAIL_PARTS:
            return config
        if len(parts) == NESTED_PARTS and parts[3] == "versions":
            return {"items": self.data["version_summaries"][config["config_id"]], "next_cursor": None}
        if len(parts) == VERSION_PARTS and parts[3] == "versions":
            return self.data["versions"][config["config_id"]].get(parts[4])
        return None

    def _schedule(self, parts: list[str], _query: dict[str, list[str]]) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return the detail of one schedule."""
        if len(parts) != DETAIL_PARTS:
            return None
        return next((item for item in self.schedules if item["schedule_id"] == parts[2]), None)

    def _account(self, parts: list[str], _query: dict[str, list[str]]) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return the API tokens of one account."""
        if len(parts) == NESTED_PARTS and parts[3] == "tokens":
            return self.data["tokens"].get(parts[2], [])
        return None


def _unused_port() -> int:
    """Reserve an available loopback port for the local Vite process."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _vite_startup_message(message: str, output: BinaryIO) -> str:
    """Include the last 4 KiB of Vite's output in a startup error."""
    limit = 4096
    size = output.seek(0, os.SEEK_END)
    output.seek(max(0, size - limit))
    tail = output.read(limit).decode(errors="replace").strip()
    return f"{message}\n{tail}" if tail else message


def _wait_for_vite(base_url: str, process: subprocess.Popen[bytes], output: BinaryIO) -> None:
    """Wait until Vite answers, or report a useful startup error."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            message = _vite_startup_message(f"Vite exited with status {process.returncode}", output)
            raise RuntimeError(message)
        try:
            with urlopen(base_url, timeout=1) as response:  # noqa: S310 - local Vite only
                if response.status == HTTP_OK:
                    return
        except (URLError, TimeoutError):
            time.sleep(0.2)
    message = _vite_startup_message("Vite did not start within 30 seconds", output)
    raise TimeoutError(message)


@dataclass
class Shots:
    """The screens checked so far, with their images when the capture updates them."""

    update: bool
    images: dict[str, bytes] = field(default_factory=dict)


def _capture(page: Page, filename: str, shots: Shots, *, full_page: bool = True) -> None:
    """Wait for paint, record the screen as checked and collect its image when updating."""
    # A pointer left over a row or a chart would show its hover state or open a tooltip.
    page.mouse.move(0, 0)
    page.wait_for_timeout(300)
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    shots.images[filename] = (
        page.screenshot(full_page=full_page, animations="disabled", style=SCREENSHOT_STYLE) if shots.update else b""
    )


def _visit(page: Page, base_url: str, path: str) -> None:
    """Open a screen using the same route a user would visit."""
    page.goto(f"{base_url}{path}", wait_until="domcontentloaded")


def _check_configurations(page: Page, base_url: str, shots: Shots) -> None:
    """Sign in, then check the configuration list, the review of a dropped file and the Start a run dialog."""
    _visit(page, base_url, "/")
    page.get_by_label("Account name").fill("Benito")
    page.get_by_label("Password").fill("illustrative-password")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_text("NetBox inventory").first).to_be_visible()
    _capture(page, "configurations.png", shots)

    page.locator('input[type="file"]').set_input_files(CONFIGURATION_FILE)
    expect(page.get_by_role("dialog", name="Register a new configuration")).to_be_visible()
    expect(page.get_by_text("Valid against branch main")).to_be_visible()
    _capture(page, "register-configuration-review.png", shots, full_page=False)

    _visit(page, base_url, "/configs/netbox-inventory")
    expect(page.get_by_text("NetBox inventory").first).to_be_visible()
    _capture(page, "configuration-detail.png", shots)

    page.get_by_role("button", name="Start run").first.click()
    dialog = page.get_by_role("dialog", name="Start a run")
    dialog.get_by_label("Destination branch").fill("sync/demo")
    expect(dialog.get_by_role("button", name="Create plan")).to_be_enabled()
    _capture(page, "start-run-dialog.png", shots, full_page=False)

    # The radio and the checkbox are visually hidden inputs: select them by their visible text.
    dialog.get_by_text("Sync without review").click()
    dialog.get_by_text("I confirm this run writes").click()
    expect(dialog.get_by_role("button", name="Sync now")).to_be_enabled()
    _capture(page, "start-run-sync-without-review.png", shots, full_page=False)


def _check_runs(page: Page, base_url: str, shots: Shots) -> None:
    """Check the runs list, a plan waiting for review with its dialogs and log, and failed runs."""
    _visit(page, base_url, "/runs")
    expect(page.get_by_text("run-0108").first).to_be_visible()
    _capture(page, "runs.png", shots)

    _visit(page, base_url, "/runs/run-0108")
    expect(page.get_by_text("run-0108").first).to_be_visible()
    _capture(page, "run-plan-ready.png", shots)

    page.get_by_role("button", name="Check the plan").click()
    expect(page.get_by_role("dialog", name="Check the plan")).to_be_visible()
    _capture(page, "run-check-plan-dialog.png", shots, full_page=False)
    page.keyboard.press("Escape")

    page.get_by_role("button", name="Apply 39 changes", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").first.fill("sync/demo")
    expect(dialog.get_by_role("button", name="Apply 39 changes", exact=True)).to_be_enabled()
    _capture(page, "run-apply-dialog.png", shots, full_page=False)
    page.keyboard.press("Escape")

    page.get_by_role("button", name="Log", exact=True).first.click()
    page.get_by_placeholder("Search the log").fill("source.example.test")
    expect(page.get_by_text("Read 312 DcimDevice records").first).to_be_visible()
    _capture(page, "run-step-log.png", shots, full_page=False)

    _visit(page, base_url, "/runs/run-0108?changes=true&action=create")
    expect(page.get_by_text("create-device-01").first).to_be_visible()
    _capture(page, "plan-review.png", shots, full_page=False)

    _visit(page, base_url, "/runs/run-0106")
    expect(
        page.get_by_role("heading", name="The connection to the source or the destination timed out")
    ).to_be_visible()
    # The log of the failed step opens by itself; it renders only the lines in the viewport, so the
    # capture scrolls to the failure notice and its log instead of taking the whole page.
    page.evaluate(
        "() => window.scrollTo(0, document.getElementById('failure-title').getBoundingClientRect().top"
        " + window.scrollY - 120)"
    )
    expect(page.get_by_text("ConnectTimeout: no answer from source.example.test").first).to_be_visible()
    _capture(page, "run-failed.png", shots, full_page=False)

    _visit(page, base_url, "/runs/run-0109")
    expect(page.get_by_text("Check the plan before you resume.")).to_be_visible()
    _capture(page, "run-interrupted-check-required.png", shots, full_page=False)

    _visit(page, base_url, "/runs/run-0110")
    page.get_by_role("button", name="Resume the apply").click()
    expect(page.get_by_role("dialog").get_by_text("10 written, 0 not confirmed, 6 not reached.")).to_be_visible()
    _capture(page, "run-resume-dialog.png", shots, full_page=False)


def _check_schedules(page: Page, base_url: str, shots: Shots) -> None:
    """Check the schedules list, a schedule with a newer configuration version and the schedule form."""
    _visit(page, base_url, "/schedules")
    expect(page.get_by_text("netbox-inventory-monthly").first).to_be_visible()
    expect(page.get_by_text("nautobot-sites-weekday-plan").first).to_be_visible()
    _capture(page, "schedules.png", shots)

    _visit(page, base_url, "/schedules/sch-netbox-monthly")
    expect(page.get_by_role("button", name="Change to version 3")).to_be_visible()
    expect(page.get_by_text("Schedule created")).to_be_visible()
    _capture(page, "schedule-detail.png", shots)

    _visit(page, base_url, "/schedules")
    # The form is taller than the viewport: show all of it, then restore the viewport.
    page.set_viewport_size(TALL_VIEWPORT)
    page.get_by_role("button", name="Create schedule").click()
    dialog = page.get_by_role("dialog", name="Create a schedule")
    name = dialog.get_by_role("textbox", name="Name", exact=True)
    name.fill("netbox-inventory-nightly")
    dialog.get_by_role("button", name="Configuration and version").click()
    page.get_by_role("option", name="NetBox inventory, version 3, the latest").click()
    dialog.get_by_label("Time", exact=True).fill("03:30")
    dialog.get_by_text("Plan and write", exact=True).click()
    dialog.get_by_text("Branch review", exact=True).click()
    expect(dialog.get_by_text("30 3 * * *")).to_be_visible()
    name.scroll_into_view_if_needed()
    _capture(page, "schedule-form.png", shots, full_page=False)
    page.set_viewport_size(VIEWPORT)


def _check_adapters(page: Page, base_url: str, shots: Shots) -> None:
    """Check the adapters list, the new source form, the install form and the answer of a check."""
    _visit(page, base_url, "/adapters")
    expect(page.get_by_text("peeringmanager").first).to_be_visible()
    _capture(page, "adapters.png", shots)

    page.get_by_text("opsmill-infrahub-sync-adapters").first.click()
    page.get_by_role("button", name="Install from opsmill-infrahub-sync-adapters").click()
    page.get_by_label("Tag or commit").fill("netbox/v1.1.0")
    page.get_by_label("Directory").fill("adapters/netbox")
    expect(page.get_by_role("button", name="Check", exact=True)).to_be_enabled()
    _capture(page, "adapter-install.png", shots, full_page=False)

    _visit(page, base_url, "/adapters")
    page.get_by_text("opsmill-infrahub-sync-adapters").first.click()
    page.get_by_role("button", name="Install from opsmill-infrahub-sync-adapters").click()
    page.get_by_label("Tag or commit").fill("netbox/v1.1.0")
    page.get_by_label("Directory").fill("adapters/netbox")
    page.get_by_role("button", name="Check", exact=True).click()
    expect(page.get_by_text("Check passed: netbox 1.1.0 can be installed").first).to_be_visible()
    _capture(page, "adapter-install-check.png", shots, full_page=False)

    # The Add the OpsMill repository button shows only while no adapter source has the address of
    # that repository: show a deployment with no adapter source and no adapter for this screen only.
    empty_lists = re.compile(r".*/api/(adapters|adapter-sources)(\?.*)?$")

    def no_adapters(route: Route) -> None:
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"items": [], "next_cursor": None}))

    page.route(empty_lists, no_adapters)
    _visit(page, base_url, "/adapters")
    page.get_by_text("Add a source").first.click()
    expect(page.get_by_role("button", name="Add the OpsMill repository")).to_be_visible()
    _capture(page, "adapter-add-source.png", shots, full_page=False)
    page.unroute(empty_lists, no_adapters)


def _check_credentials(page: Page, base_url: str, shots: Shots) -> None:
    """Check the credentials list, the new credential form and the actions of a credential."""
    _visit(page, base_url, "/credentials")
    expect(page.get_by_text("infrahub-token").first).to_be_visible()
    _capture(page, "credentials.png", shots)

    page.get_by_role("button", name="New credential").click()
    page.get_by_role("textbox", name="Name", exact=True).fill("netbox-lab")
    page.get_by_role("textbox", name="Description", exact=True).fill("NetBox lab source, read-only account")
    expect(page.get_by_role("radio", name="Token", exact=True)).to_be_checked()
    _capture(page, "credential-new.png", shots, full_page=False)

    _visit(page, base_url, "/credentials")
    page.get_by_role("button", name="Actions for infrahub-token").click()
    expect(page.get_by_role("menuitem", name="Change value")).to_be_visible()
    _capture(page, "credential-actions.png", shots, full_page=False)


def _check_accounts(page: Page, base_url: str, shots: Shots) -> None:
    """Check the API token form of the signed-in account and the accounts list with its dialogs."""
    _visit(page, base_url, "/account")
    page.get_by_role("button", name="Create a token").click()
    dialog = page.get_by_role("dialog", name="Create an API token")
    dialog.get_by_role("textbox", name="Name", exact=True).fill("inventory-report")
    expect(dialog.get_by_role("button", name="Create token")).to_be_enabled()
    # Opening the dialog scrolled the page to its button; show the dialog over the top of the page.
    page.evaluate("() => window.scrollTo(0, 0)")
    _capture(page, "my-account-tokens.png", shots, full_page=False)

    _visit(page, base_url, "/accounts")
    expect(page.get_by_text("demo-viewer").first).to_be_visible()
    _capture(page, "accounts.png", shots)

    page.get_by_role("button", name="Actions for Yvonne").click()
    page.get_by_role("menuitem", name="View API tokens").click()
    expect(page.get_by_role("dialog").get_by_text("nightly-report")).to_be_visible()
    _capture(page, "account-api-tokens.png", shots, full_page=False)

    _visit(page, base_url, "/accounts")
    page.get_by_role("button", name="Create an account").click()
    dialog = page.get_by_role("dialog", name="Create an account")
    dialog.get_by_role("textbox", name="Name", exact=True).fill("Martin")
    configuration_manager = dialog.get_by_role("button", name="Configuration Manager")
    configuration_manager.click()
    expect(configuration_manager).to_have_attribute("aria-pressed", "true")
    # The role rows make the dialog taller than the viewport: show all of it, then restore the viewport.
    page.set_viewport_size({"width": VIEWPORT["width"], "height": 1000})
    _capture(page, "account-create.png", shots, full_page=False)
    page.set_viewport_size(VIEWPORT)


def _check_health(page: Page, base_url: str, shots: Shots) -> None:
    """Check the health page."""
    _visit(page, base_url, "/health")
    expect(page.get_by_text("Healthy").first).to_be_visible()
    expect(page.get_by_text("demo-worker")).to_be_visible()
    _capture(page, "health.png", shots)


def _check_pages(page: Page, base_url: str, shots: Shots) -> None:
    """Check every documented UI state, area by area, and collect their images when updating."""
    for check in (
        _check_configurations,
        _check_runs,
        _check_schedules,
        _check_adapters,
        _check_credentials,
        _check_accounts,
        _check_health,
    ):
        check(page, base_url, shots)


def _check_and_save(page: Page, base_url: str, *, update: bool) -> None:
    """Publish the captured images only after every page and API request passes."""
    sample_api = SampleAPI()
    page.route("**/api/**", sample_api.respond)
    shots = Shots(update=update)
    _check_pages(page, base_url, shots)
    if sample_api.unhandled:
        message = f"Unmodeled sample API requests: {', '.join(sorted(set(sample_api.unhandled)))}"
        raise RuntimeError(message)
    if update:
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for filename, image in shots.images.items():
            (OUTPUT / filename).write_bytes(image)
        sys.stdout.write(f"Updated {len(shots.images)} screenshots in {OUTPUT}\n")
    else:
        sys.stdout.write(
            f"Checked {len(shots.images)} screenshot pages; set UPDATE_DOCS_SCREENSHOTS=1 to update PNGs\n"
        )


def capture(*, update: bool = False, channel: str | None = None) -> None:
    """Check the documented screens and optionally regenerate their PNGs."""
    vite = FRONTEND / "node_modules/.bin/vite"
    if not vite.exists():
        message = "Install frontend dependencies with: cd frontend && pnpm install --frozen-lockfile"
        raise RuntimeError(message)
    port = _unused_port()
    base_url = f"http://127.0.0.1:{port}"
    with (
        tempfile.TemporaryFile(mode="a+b") as output,
        subprocess.Popen(  # noqa: S603 - fixed local executable and explicit arguments
            [str(vite), "dev", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
            cwd=FRONTEND,
            stdout=output,
            stderr=subprocess.STDOUT,
        ) as process,
    ):
        try:
            _wait_for_vite(base_url, process, output)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=channel, headless=True)
                try:
                    page = browser.new_page(
                        viewport=VIEWPORT,
                        device_scale_factor=1,
                        color_scheme="light",
                        timezone_id="Europe/Paris",
                    )
                    page.clock.install(time=FROZEN_TIME)
                    _check_and_save(page, base_url, update=update)
                finally:
                    browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def main() -> None:
    """Run screenshot capture directly from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="Playwright browser channel, such as chrome")
    args = parser.parse_args()
    capture(update=os.environ.get("UPDATE_DOCS_SCREENSHOTS") == "1", channel=args.channel)


if __name__ == "__main__":
    main()
