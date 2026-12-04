# Shared bundle identities

[The inventory](objects.yml) contains two devices, each with a link aggregation bundle named `Po1`. Two physical members belong to the bundle on `leaf-a` and one belongs to the bundle on `leaf-b`. The device and bundle name together identify a bundle. [The schema](schema.yml) also gives each device a required serial and defines the reverse relationships.

Run the offline regression from the repository root with SDK 1.24 or later.

```bash
uv run pytest -q tests/adapters/test_infrahub_peer_dataset.py
```

The test uses the SDK's node store and projects out the serial. When both bundle identifiers are loaded, resolving all three members takes zero extra reads. When the bundle's device is omitted, Sync makes one read per distinct bundle and assigns each member to the correct device. The test supplies GraphQL responses locally and leaves the NetBox demo seed independent of this inventory.
