# Microsoft Entra ID to Infrahub example

`config.yml` reads the enabled user accounts, the security groups and the group membership of a
Microsoft Entra ID tenant through Microsoft Graph, and maps them to the kinds of `schema.yml`:
`IdentityEmployee`, `IdentityServiceAccount` and `IdentityGroup`. The
[Microsoft Graph adapter page](../../docs/docs/integrations/msgraph.mdx) explains each setting.

## Why this example has no `sync-configuration.yml`

`config.yml` is the `configuration` of a sync configuration, in the form that a registered sync configuration
has: the source block names a stored credential and states no secret. The example has no `sync-configuration.yml`
yet, for two reasons:

- The Sync package holds no declaration of the `msgraphsync` adapter. The Sync service accepts a
  sync configuration that names `msgraphsync` only after a version of
  [`adapters/msgraphsync/`](https://github.com/opsmill/infrahub-sync-adapters/tree/001-adapters-workspace/adapters/msgraphsync) of `opsmill/infrahub-sync-adapters` is installed from Git.
- The tests of this repository validate every `examples/*/sync-configuration.yml` with the copies of the adapter
  declarations in `tests/fixtures/maintained_adapters/`.

No test of this repository validates `config.yml`. The parity tests that did were removed with the
adapter projects; spec 031 (T279) moves them to `opsmill/infrahub-sync-adapters`, and when is not known.

## What the configuration needs

- The schema: `infrahubctl schema load examples/msgraphsync_to_infrahub/schema.yml`.
- An application registration in the tenant, with the Microsoft Graph application permissions
  `User.Read.All` and `Group.Read.All`, and admin consent.
- The Directory (tenant) ID and the Application (client) ID of that registration, in place of the
  placeholders `tenant_id` and `client_id` of `config.yml`.
- Two stored credentials. The field `token` of `entra-application` holds the client secret of the
  application registration:

    ```bash
    infrahub-sync credentials create entra-application
    infrahub-sync credentials create infrahub-token
    ```

`config.yml` holds no secret, no real tenant ID and no real client ID.
