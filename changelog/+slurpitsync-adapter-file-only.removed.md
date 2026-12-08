Removed the Slurp'it adapter module and its declaration from the Sync package, and the `slurpit` extra with its `[tool.uv]` conflict with the `service` extra from `pyproject.toml`. The Slurp'it adapter is now only the adapter project `adapters/slurpitsync/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source and which requires `slurpit-sdk` and `python-toon`. What changes for a deployment:

- `pip install 'infrahub-sync[slurpit]'` and `uv sync --extra slurpit` no longer exist. No custom worker image is needed for Slurp'it: the installed version carries its client.
- A Slurp'it configuration can be registered only when the Sync API holds an installed version of the Slurp'it adapter. Without one, registration is refused with the finding `missing-adapter`.
- A run of a Slurp'it configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` of a v2 configuration whose source is `slurpitsync` needs the Sync API, with an installed version of the Slurp'it adapter.
