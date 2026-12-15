# Open questions: Write a sync configuration

1. Is a kind in `configuration.order` that has no `schema_mapping` entry refused, ignored or does the run fail? `reference/config.mdx` line 97 says every kind needs an entry; no check in the code refuses it. A maintainer of Infrahub Sync can answer. The page holds a TODO.
2. Which of `configuration_metadata` and `omissions` should readers write, and where are they documented? Already raised on `reference/config.mdx` (TODO there); the page points to the reference.
3. Which records must Nautobot hold for the adapter to read them (the Nautobot adapter page says a `status` on locations and devices and a `role` on devices)? The adapter code in `opsmill/infrahub-sync-adapters` origin/main has no check for either; the adapter maintainer can confirm. Not asked of the reader on this page.
