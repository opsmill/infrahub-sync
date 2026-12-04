"""Check and optionally regenerate the web interface documentation screenshots.

The browser uses the real Vite frontend with deterministic, illustrative API replies.
Set UPDATE_DOCS_SCREENSHOTS=1 to write the images after all pages pass.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess  # noqa: S404 - launches the checked-in Vite executable without a shell
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

# TODO(OpsMill): Type-check optional screenshot imports when lint installs Playwright.  # noqa: FIX002
# https://github.com/opsmill/infrahub-sync/issues/459
from playwright.sync_api import (  # ty: ignore[unresolved-import] - optional screenshots extra
    Page,
    Route,
    expect,
    sync_playwright,
)

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
OUTPUT = ROOT / "docs/docs/media/web-interface"
FIXTURES = ROOT / "scripts/ui_screenshot_fixtures.json"
FROZEN_TIME = datetime(2026, 11, 28, 21, 15, tzinfo=timezone.utc)
SCREENSHOT_STYLE = 'button[aria-label="Open TanStack Devtools"] { display: none !important; }'
DETAIL_PARTS = 3
NESTED_PARTS = 4
VERSION_PARTS = 5
HTTP_OK = 200


def _plan() -> dict[str, Any]:
    """Build a saved plan with the same counts shown in the example run."""
    operations: list[dict[str, Any]] = []
    for action, count in (("create", 32), ("update", 7), ("delete", 1)):
        for number in range(1, count + 1):
            name = f"{action}-device-{number:02d}"
            operations.append(
                {
                    "operation_id": f"{action}-{number:02d}",
                    "action": action,
                    "kind": "InfraDevice",
                    "identity": {"name": name},
                    "tier": 0,
                    "payload": {"name": name, "status": "active"},
                    "relationships": [],
                }
            )
    return {
        "run_id": "run-0108",
        "checksum": "a1b2c3d4e5f6",
        "checksum_ok": True,
        "verification_notes": [],
        "summary": {
            "by_action": {"create": 32, "update": 7, "delete": 1},
            "by_kind": {"InfraDevice": 40},
            "total": 40,
            "delete_operations_computed": True,
            "deletes_not_executed": 1,
            "left_out": 0,
            "left_out_with_problem": 0,
            "left_out_dependent": 0,
            "problems": 0,
            "kept": 0,
            "dropdown_values_checked": True,
        },
        "operations": operations,
        "destination_branch": "sync/demo",
        "schema_fingerprint": "illustrative-schema",
    }


class SampleAPI:
    """Serve a fixed, secret-free API model to the screenshot browser."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = json.loads(FIXTURES.read_text())
        self.configs: list[dict[str, Any]] = self.data["configs"]
        self.runs: list[dict[str, Any]] = self.data["runs"]
        self.plan = _plan()
        self.unhandled: list[str] = []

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

        if request.method == "POST" and path == "/auth/sign-in":
            data = {
                "token": "illustrative-session",
                "account": self.data["accounts"][1],
                "idle_seconds": 3600,
            }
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

    def _get(self, path: str, query: dict[str, list[str]]) -> Any:  # noqa: ANN401, PLR0911 - heterogeneous fixture JSON
        """Return the relevant fixed response for a GET request."""
        if path == "/me":
            return {"actor": "Benito", "administrator": True, "approval_required": True}
        if path == "/version":
            return {"server_version": "3.0.0a6", "api_versions": ["3"], "stability": "alpha", "sdk_version": "1.24.0"}
        if path == "/health":
            return self.data["health"]
        if path == "/configs":
            return {"items": self.configs, "next_cursor": None}
        if path == "/runs":
            config_id = query.get("config_id", [None])[0]
            items = [run for run in self.runs if config_id is None or run["config_id"] == config_id]
            return {"items": items, "next_cursor": None}
        if path == "/credentials":
            return {"items": self.data["credentials"], "next_offset": None}
        if path == "/accounts":
            state = query.get("state", ["all"])[0]
            return [
                account
                for account in self.data["accounts"]
                if state == "all" or (state == "disabled") == account["disabled"]
            ]
        if path == "/schedules":
            return {"items": [], "next_cursor": None}
        if path.startswith("/runs/"):
            return self._run(path)
        if path.startswith("/configs/"):
            return self._config(path)
        return None

    def _run(self, path: str) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return run detail or the saved review plan."""
        parts = path.split("/")
        run = next((item for item in self.runs if item["run_id"] == parts[2]), None)
        if run is None:
            return None
        if len(parts) == NESTED_PARTS and parts[3] == "plan":
            return self.plan if run["run_id"] == "run-0108" else None
        if len(parts) != DETAIL_PARTS:
            return None
        if run["run_id"] == "run-0108":
            run = {
                **run,
                "artifact_refs": [
                    {
                        "artifact_id": "plan-review",
                        "run_id": run["run_id"],
                        "kind": "plan",
                        "media_type": "application/json",
                        "digest": "a1b2c3d4e5f6",
                        "size": 1024,
                        "object_key": "illustrative/plan",
                        "manifest_key": "illustrative/manifest",
                        "created_at": run["finished_at"],
                    }
                ],
            }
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
            "orchestration": [],
            "resumes": [],
            "credentials_used": credentials_used,
            "automatic_resumes": [],
            "automatic_resume_count": 0,
        }

    def _config(self, path: str) -> Any:  # noqa: ANN401 - heterogeneous fixture JSON
        """Return configuration detail and its registered versions."""
        parts = path.split("/")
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


def _capture(page: Page, filename: str, images: dict[str, bytes] | None, *, full_page: bool = True) -> None:
    """Wait for paint and collect the image when screenshot mode is enabled."""
    page.wait_for_timeout(300)
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    if images is not None:
        images[filename] = page.screenshot(
            full_page=full_page,
            animations="disabled",
            style=SCREENSHOT_STYLE,
        )


def _visit(page: Page, base_url: str, path: str) -> None:
    """Open a screen using the same route a user would visit."""
    page.goto(f"{base_url}{path}", wait_until="domcontentloaded")


def _check_pages(page: Page, base_url: str, images: dict[str, bytes] | None) -> None:
    """Check seven UI states and optionally capture their images."""
    _visit(page, base_url, "/")
    page.get_by_label("Account name").fill("Benito")
    page.get_by_label("Password").fill("illustrative-password")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_text("NetBox inventory").first).to_be_visible()
    _capture(page, "configurations.png", images)

    _visit(page, base_url, "/configs/netbox-inventory")
    expect(page.get_by_text("NetBox inventory").first).to_be_visible()
    _capture(page, "configuration-detail.png", images)

    _visit(page, base_url, "/runs")
    expect(page.get_by_text("run-0108").first).to_be_visible()
    _capture(page, "runs.png", images)

    _visit(page, base_url, "/runs/run-0108")
    expect(page.get_by_text("run-0108").first).to_be_visible()
    _capture(page, "run-plan-ready.png", images)

    _visit(page, base_url, "/runs/run-0108?changes=true&action=create")
    expect(page.get_by_text("create-device-01").first).to_be_visible()
    _capture(page, "plan-review.png", images, full_page=False)

    _visit(page, base_url, "/credentials")
    expect(page.get_by_text("infrahub-token").first).to_be_visible()
    _capture(page, "credentials.png", images)

    _visit(page, base_url, "/accounts")
    expect(page.get_by_text("demo-viewer").first).to_be_visible()
    _capture(page, "accounts.png", images)


def _check_and_save(page: Page, base_url: str, *, update: bool) -> None:
    """Publish the captured images only after every page and API request passes."""
    sample_api = SampleAPI()
    page.route("**/api/**", sample_api.respond)
    images: dict[str, bytes] | None = {} if update else None
    _check_pages(page, base_url, images)
    if sample_api.unhandled:
        message = f"Unmodeled sample API requests: {', '.join(sorted(set(sample_api.unhandled)))}"
        raise RuntimeError(message)
    if images is not None:
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for filename, image in images.items():
            (OUTPUT / filename).write_bytes(image)
        sys.stdout.write(f"Updated seven screenshots in {OUTPUT}\n")
    else:
        sys.stdout.write("Checked seven screenshot pages; set UPDATE_DOCS_SCREENSHOTS=1 to update PNGs\n")


def capture(*, update: bool = False, channel: str | None = None) -> None:
    """Check the seven screens and optionally regenerate their PNGs."""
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
                        viewport={"width": 1200, "height": 765},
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
