"""The adapter module of the marker project. It writes a marker file when it is imported."""

from pathlib import Path

Path(__file__).with_name("MARKER-adapter-imported").touch()


class MarkerAdapter:
    """Named by the declaration; never loaded by a build."""


class MarkerModel:
    """Named by the declaration; never loaded by a build."""
