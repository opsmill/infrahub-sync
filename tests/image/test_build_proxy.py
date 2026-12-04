"""Check the pinned image tools against the proxy behavior required for adapter builds."""

from __future__ import annotations

import pytest

from tests.image.conftest import REPO_ROOT, docker


@pytest.mark.docker
def test_image_uv_and_git_use_the_proxy_and_private_ca(image_ref: str) -> None:
    """Run the standalone local proxy probe inside the runtime image."""
    result = docker(
        [
            "run",
            "--rm",
            "--read-only",
            "--network=none",
            "--tmpfs",
            "/tmp:mode=1777,size=256m",  # noqa: S108 - container tmpfs
            "--mount",
            f"type=bind,source={REPO_ROOT / 'tests'},target=/image-tests/tests,readonly",
            "--env",
            "PYTHONPATH=/image-tests",
            "--entrypoint",
            "python",
            image_ref,
            "/image-tests/tests/image/build_proxy_probe.py",
        ]
    )
    assert result.returncode == 0, result.stderr
