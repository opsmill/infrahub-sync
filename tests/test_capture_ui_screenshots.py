"""Regression coverage for updating the web interface guide images."""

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
