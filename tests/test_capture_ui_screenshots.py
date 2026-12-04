"""Regression coverage for updating the web interface guide images."""

import os
from pathlib import Path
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
