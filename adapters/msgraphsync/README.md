# Microsoft Graph adapter project

This project builds the adapter file of the `msgraphsync` source adapter, which reads users, groups and
group membership from Microsoft Entra ID through Microsoft Graph. The recipe for an adapter project is
[`adapters/README.md`](../README.md). The page for a user of the adapter is
[`docs/docs/adapters/msgraphsync.mdx`](../../docs/docs/adapters/msgraphsync.mdx).

```bash
uv run infrahub-sync adapters build adapters/msgraphsync --output /tmp/adapter-files   # from the repository root
cd adapters/msgraphsync && uv run pytest                                               # the unit tests
```

## How this project differs from the recipe

- **No packaged declaration.** The Sync package never had a declaration for this adapter, so
  `infrahub-sync-adapter.json` is its first declaration. Each fact is justified in
  [Declaration facts](#declaration-facts).
- **This project is the only source of the adapter.** The module `infrahub_sync/adapters/msgraphsync.py`
  left the Sync package (spec 031, T071). Until then, `infrahub_sync_msgraphsync/adapter.py` was that
  module with one addition: how a registered run selects its credentials. See
  [Credentials of a registered run](#credentials-of-a-registered-run). The test
  `tests/adapters_parity/test_msgraphsync_project.py` asserts the plan fingerprint, the plan rows, the
  requests and the settings that the module gave.
- **The vendor clients are in no extra of Sync.** `msgraph-sdk` and `azure-identity` are the two
  distributions that the documentation of release 2.1.0 names. The lower bounds are the versions that the
  unit tests ran with (`dev/specs/001-entraid-source-adapter/research.md`): `msgraph-sdk>=1.65,<2` and
  `azure-identity>=1.27,<2`. The adapter also imports `msgraph_core`, `kiota_abstractions`, `kiota_http`,
  `kiota_authentication_azure` and `azure.core`, which these two distributions require.
- **The file holds compiled code.** `aiohttp`, `frozenlist`, `multidict`, `propcache` and `yarl` are
  compiled, so the file states `cp313` and one platform (`linux_x86_64` or `linux_aarch64`). Build one
  file for each platform with `--platform`. The adapter does not import these five libraries when it is
  loaded.
- **The file adds to the namespace `opentelemetry`.** It carries `opentelemetry-sdk` and
  `opentelemetry-semantic-conventions`, which install `opentelemetry/sdk` and `opentelemetry/semconv`.
  Sync provides `opentelemetry-api` under the same namespace
  (`dev/specs/031-registered-adapters/research.md`, R3 and R23).
- **The logger name changes.** The module names its logger after itself, so the name is
  `infrahub_sync_msgraphsync.adapter` and no longer starts with `infrahub_sync.`.

## Credentials of a registered run

Before this project, the adapter read `MSGRAPH_TENANT_ID`, `MSGRAPH_CLIENT_ID` and
`MSGRAPH_CLIENT_SECRET` from the environment, refused a `client_secret` setting, and with `auth: default`
built `DefaultAzureCredential`, which reads the Azure credentials of the computer. It also refused the
marker that Sync adds to the settings of a registered run as an unknown setting, so a registered run
could not build the adapter.

In a registered run (`is_registered_context`, `adapter.py:234`), the adapter of this project:

- Takes `tenant_id` and `client_id` from the settings of the source block (`adapter.py:278-279`).
- Takes the client secret from the setting `client_secret`, which Sync fills from the stored credential
  that the source block names (`adapter.py:276-277`).
- Reads no environment variable in its own code, and does not read the `environ` argument of
  `from_settings`. See the limit below for the vendor library.
- Refuses `auth: default` before any credential is built (`adapter.py:268-274`). The declaration does not
  allow the setting `auth`, so validation refuses it first; this check is the second barrier.
- Names the missing settings, and never a value, when one of the three values is absent
  (`adapter.py:280-291`).

Outside a registered run nothing changes: the environment wins over the settings, and a `client_secret`
setting is refused. NetBox, Nautobot, ACI, generic REST and IP Fabric keep their environment lookup
outside a registered run in the same way (`select_runtime_credential`, `is_registered_context`).

**Limit: `azure-identity` reads the environment.** `ClientSecretCredential` is built without an
`authority` (`adapter.py:484`), so the library reads `AZURE_AUTHORITY_HOST`, the address of the sign-in
service that receives the client secret, and `AZURE_REGIONAL_AUTHORITY_NAME` from the environment of the
worker (`azure/identity/_internal/utils.py`, `msal_credentials.py`). The IP Fabric adapter pins such
defaults of its client in a registered run. This project does not: pinning the authority would need the
settings to record the context, and would remove the only way to select another Microsoft cloud. This is
an open decision.

Two messages still name the environment variables in a registered run, because the settings do not record
the context: the message of `build_credential` (`adapter.py:482`) and the message of a refused token
(`_authentication_error`).

## Declaration facts

The line numbers are those of `infrahub_sync_msgraphsync/adapter.py`.

| Fact | Value | Justification |
|---|---|---|
| `roles` | `source` | The constructor refuses any other target (line 1012). The model refuses `create`, `update` and `delete` (lines 847-857). |
| `allowed_settings` | `client_id`, `client_secret`, `collections`, `graph_url`, `max_retries`, `membership`, `page_size`, `select`, `tenant_id`, `timeout` | The names of `ALLOWED_SETTINGS` (lines 131-142) other than `auth`, each read in `from_settings` (lines 250-251, 278-279 and 326-332), and `client_secret`, which a registered run accepts (line 262). `auth` is left out on purpose: see below. |
| `credential_setting_paths` | `client_secret` | The only setting that holds a secret. The settings keep it out of their text form (`repr=False`, line 205). `tenant_id` and `client_id` are identifiers that the configuration file may state today (lines 250-251), so they are not credential settings. |
| `credential_fields` | `fixed`: `client_secret` filled by the stored field `token` | A stored credential has the fields `username`, `password` and `token` (`CredentialField` in `infrahub_sync/adapter_files/declaration.py`). The adapter needs one secret, as `slurpitsync` (`api_key`) and `ipfabricsync` (`auth`) do, and both declare `token`. `by_setting` is not used: see below. |
| `incremental_extraction` | `false` | The module defines neither `cursor_tier_for` nor `list_changed_since`. Every run reads the full collections. The rule that ties the flag to these two functions is `tests/configuration/test_adapter_setting_conformance.py`; the parity test of this project applies the same rule to the project. |
| `rules` | none | The only known rule, `relative-mapping-endpoints`, is for a `mapping` that is a request path. Here `mapping` is a collection name that `resolve_collection` checks against a closed list, and the adapter sends the token to the host of `graph_url` only (`allowed_hosts`). |
| `credential_environment_hints` | `MSGRAPH_TENANT_ID`, `MSGRAPH_CLIENT_ID`, `MSGRAPH_CLIENT_SECRET` | The three variables that the adapter reads outside a registered run (lines 127-129). A registered run does not read them. |
| `request_error_modules` | none | Sync uses a prefix to read the HTTP status of a class named `RequestError` that holds the response as `req` (`infrahub_sync/service/failure_cause.py`). The adapter raises `MsgraphRequestError`, which has `status` and no `req` (line 158), and wraps `httpx.RequestError` (line 665). |
| `entry` | `infrahub_sync_msgraphsync.adapter:MsgraphsyncAdapter`, `:MsgraphsyncModel` | The two classes of the module. |
| `version`, `sync_versions` | `1.0.0`, `>=3.0.0a1,<4` | Equal to `pyproject.toml`. |

Facts that are a choice, and the other option:

- **`client_secret` is filled by `token`, not by `password`.** The other option is `client_id` filled by
  `username` and `client_secret` filled by `password`, which would keep the application ID with its
  secret in one stored credential. It was not chosen because the adapter treats the client ID as an
  identifier, not as a secret.
- **`fixed`, not `by_setting` on `auth`.** A `by_setting` map needs its selecting setting to be an
  allowed setting, and the messages of Sync for an unknown value name the setting `auth_method`, which
  this adapter does not have.
- **`auth` is not an allowed setting, although the code reads it (line 267).** Two reasons. A block
  that names a stored credential cannot state a setting called `auth`: the package format refuses it
  for every adapter (`CREDENTIAL_SETTING_NAMES` in `infrahub_sync/configuration/models.py`). A block that
  names no credential has no client secret, and its only other use of `auth` is the value `default`,
  which a registered run refuses. So a registered package always runs with the default,
  `client_secret`, and validation refuses a package that states `auth`. The declarations of
  `genericrestapi` and `prometheus` leave out settings in the same way
  (`tests/configuration/test_adapter_setting_conformance.py`). The other option is to allow `auth`: the
  refusal of `default` would then come from the adapter when the run starts (line 268), not from
  validation.
- **The hints name variables that a registered run does not read.** The declarations of the other adapter
  projects do the same: the hint is for the direct use of an adapter.

## Tests

`tests/` holds copies of `tests/adapters/test_msgraphsync_adapter.py`, `test_msgraphsync_graph.py`,
`test_msgraphsync_settings.py` and `msgraphsync_fakes.py`, with the name of the package changed, and
`test_msgraphsync_registered_credentials.py`, which is new. At the repository root these tests are skipped,
because the root environment does not have `msgraph-sdk`. In this project they run.
