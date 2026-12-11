"""A site of the flow tests over the product store of an API of the account tests (spec 031).

Not a test module. A test that needs both a real run and the HTTP API uses the fixture ``site`` of
``test_flow_adapter_loading.py`` (under the name ``flow_site``) and the API of ``account_api.py``,
and joins them with :func:`site_over`, so the run and the requests read one product store.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.test_configuration_adapters import _sample_as_packaged
from tests.service.test_flow_adapter_loading import _DESTINATION_CREDENTIAL

if TYPE_CHECKING:
    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.product_store import ConfigurationVersion
    from tests.service.account_api import AccountApi
    from tests.service.test_flow_adapter_loading import Site

OVERRIDE = "acme_adapter.adapter:AcmeAdapter"


def site_over(api: AccountApi, site: Site) -> Site:
    """Return the site of the flow tests over the product store of the API."""
    site.projection = api.store
    create_stored_credential_names(api.store, _DESTINATION_CREDENTIAL)
    return site


def run_adapter(api: AccountApi, run_id: str) -> dict[str, Any] | None:
    """Return the field ``adapter`` of a run, as ``GET /runs/{run_id}`` answers it."""
    response = api.client.get(f"/runs/{run_id}", headers=api.token_headers("root"))
    assert response.status_code == 200, response.text
    return response.json()["adapter"]


def stored_before_this_release(site: Site, sync_configuration: SyncConfiguration) -> ConfigurationVersion:
    """Store a configuration as a release before spec 031 did: no validation with a registered adapter version.

    The configuration uses no adapter version. A sync configuration that sets ``source.adapter`` is stored
    too, which a registration refuses today. The test adapter must have no registered version yet.
    """
    return site.projection._records.create_configuration(sync_configuration, declarations=_sample_as_packaged())
