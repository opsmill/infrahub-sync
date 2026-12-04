# Webex to Infrahub example

`config.yml` reads the locations, the workspaces and the devices of a Webex organization, and maps them
to the kinds of `schema.yml`: `WebexLocation`, `WebexWorkspace` and `WebexDevice`. The
[Webex adapter page](../../docs/docs/adapters/webex.mdx) explains each setting.

## Why this example has no `package.yml`

`config.yml` is the `configuration` of a configuration package, in the form that a registered package
has: the source block names a stored credential and states no secret. The example has no `package.yml`
yet, for two reasons:

- The Sync package holds no declaration of the `webex` adapter. The Sync service accepts a package that
  names `webex` only after the adapter file of [`adapters/webex/`](../../adapters/webex/README.md) is
  registered.
- The tests of this repository validate every `examples/*/package.yml` with the declarations of the
  Sync package.

The test `tests/adapters_parity/test_webex_project.py` validates `config.yml` as the `configuration` of
a package, with the declaration of the adapter project.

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
