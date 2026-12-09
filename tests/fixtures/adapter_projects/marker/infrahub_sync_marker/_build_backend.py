"""A build backend that writes a marker file when it is imported. A build of Sync never imports it."""

from pathlib import Path

Path(__file__).with_name("MARKER-build-backend").touch()


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):  # noqa: ARG001
    """Write a marker file; a build of Sync never calls it."""
    Path(__file__).with_name("MARKER-build-wheel").touch()
    raise RuntimeError
