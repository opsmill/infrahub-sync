"""Check the `uv` and `git` of the image against a proxy, as the sync worker and the Sync API use them.

The build worker is removed (spec 031, T246): `uv` and `git` of the image serve the install of an
adapter on the Sync API and on each sync worker, through the proxy and the private certificate
authority of the operator.
"""

from __future__ import annotations

import pytest

from tests.image.conftest import REPO_ROOT, docker


@pytest.mark.docker
def test_image_uv_and_git_use_the_proxy_and_private_ca(image_ref: str) -> None:
    """Run the probe in the image that the sync worker and the Sync API run, with no network."""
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
