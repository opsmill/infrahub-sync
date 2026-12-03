"""The package of the marker adapter. It writes a marker file when it is imported."""

from pathlib import Path

Path(__file__).with_name("MARKER-package-imported").touch()
