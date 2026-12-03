"""The `service` extra installs no vendor SDK and keeps the real `urllib3`.

`prometheus-client` left the `service` extra with the Prometheus adapter (spec 031, T067); the
adapter project `adapters/prometheus/` tests its import. `slurpit-sdk` and the extra `slurpit` left
the Sync package with the Slurp'it adapter (spec 031, T070), and `ipfabric` and the extra `ipfabric`
with the IP Fabric adapter (spec 031, T072). `tests/adapters_parity/test_slurpitsync_project.py` and
`tests/adapters_parity/test_ipfabricsync_project.py` check that no extra names them, and the adapter
projects `adapters/slurpitsync/` and `adapters/ipfabricsync/` test the adapters.
"""

from __future__ import annotations

import importlib.metadata
import sys

import pytest

requires_service_profile = pytest.mark.skipif(
    sys.version_info < (3, 11), reason="the `service` extra is only declared for python_version >= 3.11"
)


@requires_service_profile
def test_service_profile_urllib3_is_not_replaced_by_urllib3_future() -> None:
    """`urllib3-future`'s `.pth` hook silently swaps the real `urllib3` for itself at process start.

    `niquests` (an `ipfabric` dependency) requires `urllib3-future`. The IP Fabric adapter file
    carries a wheel of `urllib3-future` without the module `urllib3` and without the `.pth` hook
    (research R23), so the `service` profile, and the default Sync image, must keep the real
    `urllib3` and have no `urllib3-future`.
    """
    import urllib3

    installed_version = importlib.metadata.version("urllib3")
    assert getattr(urllib3, "__version__", None) == installed_version
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.version("urllib3-future")
