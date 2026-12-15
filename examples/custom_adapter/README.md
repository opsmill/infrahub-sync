# Custom adapter example

The `custom-example` sync configuration provides a deterministic source fixture. Its custom source
adapter reads five devices from `custom_adapter_src/mock_db.json`; a live, writable
Infrahub instance is the destination.

## Why registration refuses this example

The sync configuration names `mockdb` and sets `source.adapter` to a local Python class. Sync resolves a
custom source by its name and requires an active version with a capability declaration.
This checkout supplies the class and fixture but no installable `mockdb` adapter project.

Registration returns HTTP 422 (`configs-validation`). The response includes the
`adapter-override-not-supported` finding for `/configuration/source/adapter` and, on a
deployment without an active `mockdb` version, `missing-adapter` for `/configuration/source`.
You can also inspect the sync configuration with `infrahub-sync configs check`.

## What this directory is for

Treat it as a shape reference and a deterministic source fixture:

| File | What it shows |
| --- | --- |
| `custom_adapter_src/custom_adapter.py` | `MockdbAdapter` and `MockdbModel` — the two classes, a client, `list_records` and a full `record_to_data` |
| `custom_adapter_src/mock_db.json` | The five-device fixture the adapter reads |
| `config.yml` | The declared configuration |
| `examples/custom_adapter/sync-configuration.yml` | The registry envelope that wraps `config.yml` |

To use this example in a registered run, give `mockdb` its own adapter project and declaration,
have an administrator install a version from Git, and remove the `source.adapter` override from the sync configuration.

[Adding an adapter](../../dev/guides/adding-an-adapter.md) covers the project
layout, build and installation. [Create, review and apply a plan](../../docs/docs/plan-and-apply/create-review-apply.mdx) walks through
registering a runnable sync configuration, reviewing the plan and applying it.
