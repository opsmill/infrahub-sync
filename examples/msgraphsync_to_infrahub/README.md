# Microsoft Entra ID to Infrahub example

`config.yml` reads the enabled user accounts, the security groups and the group membership of a
Microsoft Entra ID tenant through Microsoft Graph, and maps them to the kinds of `schema.yml`:
`IdentityEmployee`, `IdentityServiceAccount` and `IdentityGroup`. The
[Microsoft Graph adapter page](../../docs/docs/adapters/msgraphsync.mdx) explains each setting.

## Why this example has no `package.yml`

`config.yml` is the `configuration` of a configuration package, in the form that a registered package
has: the source block names a stored credential and states no secret. The example has no `package.yml`
yet, for two reasons:

- The Sync package holds no declaration of the `msgraphsync` adapter. The Sync service accepts a
  package that names `msgraphsync` only after the adapter file of
  [`adapters/msgraphsync/`](../../adapters/msgraphsync/README.md) is registered.
- The tests of this repository validate every `examples/*/package.yml` with the declarations of the
  Sync package.

The test `tests/adapters_parity/test_msgraphsync_project.py` validates `config.yml` as the
`configuration` of a package, with the declaration of the adapter project.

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
