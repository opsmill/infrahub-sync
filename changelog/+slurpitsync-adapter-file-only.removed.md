Removed the Slurp'it adapter module and its declaration from the Sync package, and the `slurpit` extra with its `[tool.uv]` conflict with the `service` extra from `pyproject.toml`. The Slurp'it adapter is now only the adapter file built from `adapters/slurpitsync/`, which carries `slurpit-sdk` and `python-toon`. What changes for a deployment:

- `pip install 'infrahub-sync[slurpit]'` and `uv sync --extra slurpit` no longer exist. No custom worker image is needed for Slurp'it: the adapter file carries its client.
- A Slurp'it configuration can be registered only when the Sync API holds a registered version of the Slurp'it adapter file. Without one, registration is refused with the finding `missing-adapter`.
- A run of a Slurp'it configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` of a v2 configuration whose source is `slurpitsync` needs the Sync API, with a registered version of the Slurp'it adapter file, or the adapter file given with `--adapter-file`.
