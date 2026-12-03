# Webex adapter project

This project builds the adapter file of the `webex` source adapter, which reads locations, workspaces,
devices and other JSON resources from the Webex API with GET requests. The recipe for an adapter project
is [`adapters/README.md`](../README.md). The page for a user of the adapter is
[`docs/docs/adapters/webex.mdx`](../../docs/docs/adapters/webex.mdx).

```bash
uv run infrahub-sync adapters build adapters/webex --output /tmp/adapter-files   # from the repository root
cd adapters/webex && uv run pytest                                               # the unit tests
```

## How this project differs from the recipe

- **The adapter is built on the generic REST API adapter of the Sync package.** The adapter subclasses
  `GenericrestapiAdapter` and `GenericrestapiModel` of `infrahub_sync.adapters.genericrestapi`, which is
  part of Sync (specification 031, FR-076). The adapter file does not carry it: a run uses the version of
  the Sync release that runs it.
- **Two modules moved.** `infrahub_sync_webex/adapter.py` was a copy of `infrahub_sync/adapters/webex.py`,
  and `infrahub_sync_webex/client.py` was a copy of `infrahub_sync/adapters/webex_client.py`. Both modules
  left the Sync package with task T069 of specification 031, so this project is the only source of the
  Webex adapter. The client subclasses `RestApiClient` of `infrahub_sync.adapters.rest_api_client`, and
  the adapter imports `get_value` of `infrahub_sync.adapters.utils`. Both helpers stay in the Sync package.
- **No packaged declaration.** The Sync package never had a declaration for this adapter, so
  `infrahub-sync-adapter.json` is its first declaration. Each fact is justified in
  [Declaration facts](#declaration-facts).
- **The client was not an exact copy.** `client.py` adds how a registered run takes its credentials. See
  [Credentials of a registered run](#credentials-of-a-registered-run). Until the modules left the Sync
  package, the test `tests/adapters_parity/test_webex_project.py` compared the two copies line for line.
  It now asserts the plan fingerprint, the plan rows, the requests and the client settings that the
  modules of the Sync package gave, recorded before they were removed.
- **The logger names change.** Each module names its logger after itself, so the names are
  `infrahub_sync_webex.adapter` and `infrahub_sync_webex.client`, and no longer start with
  `infrahub_sync.`.

## Credentials of a registered run

Before this project, the client read its credentials from the environment only: the settings
`token_env`, `client_id_env`, `client_secret_env` and `refresh_token_env` name the variables
(`client.py:42-45`), and `environment_value` reads them (`client.py:55`). `org_id` and each query
parameter could also be an `{env: NAME}` reference. `WebexSettings` refuses an unknown setting, so it
also refused the marker that Sync adds to the settings of a registered run: a registered run could not
build the adapter.

In a registered run (`is_registered_context`, `client.py:143`), the client of this project:

- Takes the access token from the setting `token` (`client.py:121` and `client.py:169`). Sync fills this
  setting from the field `token` of the stored credential that the source block names.
- Refuses `auth_method: service_app` before any request (`client.py:114-120`). See
  [Declaration facts](#declaration-facts) for the reason. The declaration does not allow the setting
  `auth_method`, so validation refuses it first; the check in the client is the second barrier.
- Reads no environment variable. It refuses a setting that names an environment variable
  (`client.py:101-107`) and an `{env: NAME}` reference in `org_id`, `params` or `resources`
  (`client.py:108-113`). The declaration does not allow the four `*_env` settings either.
- Names the setting that has no value, and never a value, when the token is absent
  (`client.py:122-127`).
- Adds the released token to the values that it removes from messages, as it does for the values of the
  environment (`_credentials`, `client.py:177`).

Outside a registered run nothing changes: the credentials come from the environment, the service app is
available, and a setting `token` is refused as an unknown setting.

The module `infrahub_sync/adapters/webex_client.py` of the Sync package had none of this. It left the
Sync package with T069.

## Declaration facts

The line numbers are those of `infrahub_sync_webex/client.py`, unless the cell names `adapter.py`.

| Fact | Value | Justification |
|---|---|---|
| `roles` | `source` | The constructor refuses any other target (`adapter.py:34-36`). The client sends GET requests only, and one POST to refresh a token (lines 258-262 and 419-421). |
| `allowed_settings` | `max_retry_delay`, `org_id`, `page_size`, `params`, `resources`, `retries`, `timeout`, `token`, `url` | The fields of `WebexSettings` (lines 40-52) other than `auth_method` and the four `*_env` fields, and `token`, which a registered run takes its credential from (line 76). The five fields are left out on purpose: see below. |
| `credential_setting_paths` | `token` | The only setting that holds a secret in a registered run (line 76). The client keeps the value out of its messages (line 177). |
| `credential_fields` | `fixed`: `token` filled by the stored field `token` | A registered run authenticates with one access token (line 169). `by_setting` is not used: see below. |
| `incremental_extraction` | `false` | Neither module defines `cursor_tier_for` or `list_changed_since`. Every run reads the full resources (`model_loader`, `adapter.py:163`). The parity test applies the rule of `tests/configuration/test_adapter_setting_conformance.py` to the project. |
| `rules` | `relative-mapping-endpoints` | `mapping` is a request path, as it is for `genericrestapi` and `peeringmanager`, and the request carries the credential. The rule refuses a `mapping` with a scheme, a host, a query or a fragment when the package is validated. See below for the query. |
| `credential_environment_hints` | `WEBEX_TOKEN`, `WEBEX_CLIENT_ID`, `WEBEX_CLIENT_SECRET`, `WEBEX_REFRESH_TOKEN` | The default variables that the client reads outside a registered run (lines 42-45). A registered run does not read them. |
| `request_error_modules` | none | Sync uses a prefix to read the HTTP status of a class named `RequestError` that holds the response as `req` (`infrahub_sync/service/failure_cause.py`). The client raises `WebexHTTPError`, which has `status` and no `req` (line 131). |
| `entry` | `infrahub_sync_webex.adapter:WebexAdapter`, `:WebexModel` | The two classes of `adapter.py`. |
| `version`, `sync_versions` | `1.0.0`, `>=3.0.0a1,<4` | Equal to `pyproject.toml`. |

Facts that are a choice, and the other option:

- **A registered run accepts `auth_method: token` only. The service app is not available.** The service
  app needs three values: the client ID, the client secret and the refresh token. A stored credential
  holds `token`, or `username` and `password`, or `username` and `token`; every other set is refused,
  all three fields together included (`docs/docs/guides/credentials.mdx`, and the allowed sets in
  `infrahub_sync/product_store/models.py`). So no stored credential can fill the three settings. This is
  an open decision, because the specification of the adapter names the service app as the credential
  type for scheduled runs (`dev/specs/001-webex-adapter/spec.md`, User Story 3 and FR-004), and a
  registered package is how a scheduled run is made. Until it is decided, a registered run needs an
  access token that an administrator renews in the stored credential. The options that were not taken:
    - Map `client_id` to `username`, `client_secret` to `password` and `refresh_token` to `token`. The
      credential store refuses that set of fields.
    - State `client_id` as a plain setting of the source block, and fill two secrets from one stored
      credential. The only sets with two fields hold `username`, which Sync does not treat as a secret:
      it does not remove a released `username` from messages and logs (`collect_secret_values`).
    - A second consequence would also need a decision: Webex can return a new refresh token, and the
      client keeps it for the run only.
- **`fixed`, not `by_setting` on `auth_method`, and `auth_method` is not an allowed setting, although
  the code reads it (line 41).** A `by_setting` map with the one value `token` was tried: validation
  gives no finding for `auth_method: service_app` with it, so the refusal would come only when the run
  starts. With `auth_method` left out of the allowed settings, validation refuses a package that states
  it, with either value. A registered package always runs with the default, `token`. The declaration of
  `msgraphsync` leaves out its setting `auth` in the same way.
- **The four `*_env` settings are not allowed settings, although the code reads them (lines 42-45).** They
  name environment variables of the worker, which a registered run does not read. Validation refuses a
  package that states one.
- **The rule `relative-mapping-endpoints` refuses a query in `mapping`.** Outside a registered run the
  client accepts `mapping: /v1/example?type=desk` and merges the query with the parameters (line 428). A
  registered package states the same parameter in `resources.<kind>.params`. The other option is no rule:
  the client itself refuses a request outside the HTTPS origin of `url` (lines 198-209) and follows no
  redirect (line 283), but only when the run starts, not when the package is validated. The rule does not
  read `resources.<kind>.details`; the client checks that path when the run starts.
- **An `{env: NAME}` reference is refused in a registered run.** `org_id` and the query parameters are not
  credentials, but `is_registered_context` states that a registered run reads no environment variable for
  an address or a credential, and the settings of the package are its whole authority. A registered
  package states the value itself.
- **The hints name variables that a registered run does not read.** The declarations of the other adapter
  projects do the same: the hint is for the direct use of an adapter.

## Tests

`tests/` holds the tests that were `tests/adapters/test_webex.py` and `tests/adapters/test_webex_client.py`
of the repository root, with the names of the two modules changed, and `test_webex_registered_credentials.py`.
The root copies were removed with the modules (T069). The
recorded Webex pages under `tests/fixtures/webex/` are not copied: the parity test
`tests/adapters_parity/test_webex_project.py` of the repository root reads them.
