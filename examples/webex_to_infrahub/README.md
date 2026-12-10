# Webex to Infrahub example

`config.yml` reads the locations, the workspaces and the devices of a Webex organization, and maps them
to the kinds of `schema.yml`: `WebexLocation`, `WebexWorkspace` and `WebexDevice`. The
[Webex adapter page](../../docs/docs/integrations/webex.mdx) explains each setting.

## Why this example has no `sync-configuration.yml`

`config.yml` is the `configuration` of a sync configuration, in the form that a registered sync configuration
has: the source block names a stored credential and states no secret. The example has no `sync-configuration.yml`
yet, for two reasons:

- The Sync package holds no declaration of the `webex` adapter. The Sync service accepts a sync configuration that
  names `webex` only after a version of [`adapters/webex/`](https://github.com/opsmill/infrahub-sync-adapters/tree/001-adapters-workspace/adapters/webex) of `opsmill/infrahub-sync-adapters` is installed
  from Git.
- The tests of this repository validate every `examples/*/sync-configuration.yml` with the copies of the adapter
  declarations in `tests/fixtures/maintained_adapters/`.

No test of this repository validates `config.yml`. The parity tests that did were removed with the
adapter projects; spec 031 (T279) moves them to `opsmill/infrahub-sync-adapters`, and when is not known.

## What the configuration needs

- The schema: `infrahubctl schema load examples/webex_to_infrahub/schema.yml`.
- A Webex access token of an administrator, with the scopes `spark-admin:locations_read`,
  `spark-admin:workspaces_read` and `spark-admin:devices_read`.
- Two stored credentials. The field `token` of `webex-token` holds the Webex access token:

    ```bash
    infrahub-sync credentials create webex-token
    infrahub-sync credentials create infrahub-token
    ```

`config.yml` holds no secret and no organization identifier.
