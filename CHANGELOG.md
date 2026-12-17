# Changelog

This project uses [*towncrier*](https://towncrier.readthedocs.io/) and the changes for the upcoming release can be found in <https://github.com/opsmill/infrahub-sync/tree/main/changelog>.

<!-- towncrier release notes start -->

## [Infrahub Sync - v2.2.0](https://github.com/opsmill/infrahub-sync/tree/2.2.0) - 2026-12-17

### Added

- Added the opt-in Webex resource option `skip_unresolved_references` to drop records with unresolved single references and remove only unresolved items from list references, with warning counts for dropped records and removed list items.

### Changed

- An update in Infrahub usually no longer reads the node before it writes: the adapter uses the id and the peers the sync already read. It still reads the node first when the record has no Infrahub id, when the kind is a generic, or when a peer to remove has no known id. When the peers of a one-to-many relationship change, such as the members of a group, the adapter sends a `RelationshipAdd` with only the added peers and a `RelationshipRemove` with only the removed peers, each only when it has peers, instead of the full list of peers. Peers of a kind that the `schema_mapping` does not cover are never removed, and peers in another order no longer count as a change.
- The Infrahub adapter now reads all the nodes of a kind in pages of 500 nodes, up to 5 pages at the same time, instead of one page of 50 nodes after another. The new `pagination_size` and `max_concurrent_execution` adapter settings change these values; `max_concurrent_execution: 1` reads the pages one after another.
- The Infrahub adapter now reads the identifiers of the peers it has not read yet, such as the members of a group, up to `max_concurrent_execution` pages at the same time and for all the peer kinds together, instead of one page after another and one kind after another. `max_concurrent_execution: 1` reads them one after another, as before.
- The Infrahub adapter now sends its creates and updates in requests of 20 Upsert mutations, up to `max_concurrent_execution` requests at the same time, instead of saving each node one after another. The new `write_batch_size` and `write_concurrency` adapter settings change these values; setting both to `1` saves each node on its own, as before. When some mutations of a request fail, the others are kept, and the sync stops with an error that lists each failed node.
- When Infrahub rejects a request with HTTP 429 because it is overloaded, the Infrahub adapter now sends it again up to 30 times by default instead of 10. Before each retry it waits the number of seconds in the `Retry-After` header that Infrahub sends, or, when the response has no such header, a wait that doubles after each retry, with a random part. Each wait is at most `rate_limit_backoff_max` seconds, 60 by default, so with the default settings the retries of one request wait at most 30 minutes in total, and at most 15 minutes when every rejection carries a `Retry-After` header, which Infrahub sets to 30 seconds or less. The new settings `rate_limit_retry_enabled`, `rate_limit_max_retries`, `rate_limit_backoff_base` and `rate_limit_backoff_max` change this behavior; when `rate_limit_max_retries` is not set, the environment variable `INFRAHUB_RATE_LIMIT_MAX_RETRIES` sets the number of retries.
- When a sync loads the nodes of a kind from Infrahub, as the source or as the destination, it now finds the Infrahub node of each loaded record through an index of the records by `local_id`, built once per kind, instead of searching every node read for each record. When each record has its own `local_id` and every `local_id` is a string, as it is unless a transform changes it, the time this step takes now grows in line with the number of nodes instead of with its square. Otherwise the loader searches every node read, as before. The node stored for each record is the same as before.
- When a sync reads a kind from Infrahub, the peers of its relationships, such as the members of a group, now come as references instead of full nodes. The peers that the sync has not read yet are then read by kind, one page of ids per request, with their identifiers only, instead of one request per peer when a relationship points to a generic. Peers of kinds that the sync does not map are skipped with a warning and are no longer read.
- When a sync reads every node of a kind from Infrahub, as the source or as the destination, it now fetches only the identifiers, attributes and relationships that its schema mapping uses, instead of every attribute of each node. Incremental reads of the nodes changed since the last run select the same fields. Generic kinds and kinds whose schema lacks a mapped field are read as before.
- When a sync updates a node in Infrahub, it now reads only the fields that change before the update, and the update sends only those fields. For a group whose members change, the sync no longer reads every member with all its attributes and no longer sends the attributes that did not change.

### Fixed

- A warm sync run with `--no-full-extract` no longer fails when it has something to write to Infrahub. The destination snapshot now records the Infrahub id of each node, and a node created by the sync records its id too. So a warm run updates nodes and resolves the peers of their relationships, such as the members of a group, without reading them again. Before, an update was sent without an id, a peer of a created node was sent with its DiffSync key as its id, members of a relationship were dropped, and removals were blocked. A node edited in Infrahub since the last run now replaces the record from the snapshot instead of failing the load with `ObjectAlreadyExists`. A sync with `order:` set in its configuration now records the snapshot and the cursors that the next warm run starts from. A snapshot written by an earlier version has no Infrahub ids, so the next warm run reads those resources in full once.
- Loading the Infrahub side of a sync no longer fails with `RecursionError` when the mapped relationships form a loop, such as a device, its primary IP address and the interface of that address. To build the identifier of a peer, the adapter now converts only the identifier fields of the peer.
- Schema mapping filters now handle records whose field is empty (`""`) or null, such as a NetBox device with no description, no platform or no primary IP address. Each filter keeps or drops these records instead of stopping the load of the model:

    - `not contains` now keeps them. Before, it dropped them, so they passed neither `contains` nor `not contains`.
    - `not in` with a string value now keeps them. Before, it raised `TypeError` on a null field and dropped an empty one.
    - `in` with a string value now drops them. Before, it raised `TypeError` on a null field and kept an empty one.
    - `regex` now drops them. Before, it raised `TypeError` on a null field, and kept an empty one when the pattern matched an empty string, such as `.*`.
    - `is_ip_within`, `>`, `<`, `>=` and `<=` now drop them. Before, they raised `TypeError` or `ValueError`.

  Before, a `TypeError` or `ValueError` from a filter stopped the load of the whole model.

  `contains` and `not contains` now raise `TypeError` for a number field of `0`, as they already did for other numbers. Before, both dropped a record whose field was `0`.

## [Infrahub Sync - v2.1.0](https://github.com/opsmill/infrahub-sync/tree/2.1.0) - 2026-11-18

### Added

- Added a Webex source adapter with configurable read-only resources, token renewal, pagination and an example mapping locations, workspaces and devices with peer relationships. Default retry delays are capped by the `max_retry_delay` setting, a `Retry-After` longer than `max_retry_delay` stops the run, and `{env: ...}` references are accepted in `org_id` and `params` only; the `*_env` credential settings take environment variable names.
- Added the `msgraphsync` source adapter, which reads users, groups and group membership from Microsoft Entra ID through Microsoft Graph and loads them into Infrahub. The adapter needs the optional packages `msgraph-sdk` and `azure-identity`: `pip install msgraph-sdk azure-identity`.

### Changed

- Sync now removes peers added outside sync from a mapped relationship that holds several peers, except when a desired peer cannot be found in the store. ([#168](https://github.com/opsmill/infrahub-sync/issues/168))

### Fixed

- During an Infrahub update, a relationship that holds several peers is now fetched before its peers are compared, so stale peers are removed. ([#168](https://github.com/opsmill/infrahub-sync/issues/168))
- Running `diff` no longer forces a full extract on the next `sync --no-full-extract`. Only applied runs are used as the incremental baseline, and the reason for each per-resource full extract is logged. ([#403](https://github.com/opsmill/infrahub-sync/issues/403))
- Loading the Infrahub side of a sync now resolves relationships to nodes of the same kind before they are loaded, without including nodes excluded by filters.
- Updating an Infrahub node no longer fetches the schema from Infrahub, and the release pull request exemption from the bump-label check now requires the title to name the same version as its `release/<version>` branch.

### Housekeeping

- Releases are now prepared as a reviewable pull request instead of being committed straight to `main`. Dispatching `trigger-push-stable.yml` bumps the version, assembles `CHANGELOG.md` from the news fragments under `changelog/` and opens a `chore(release)` pull request; merging it creates the tag and publishes a GitHub Release whose body is the changelog section contributors wrote. Release Drafter, which generated release notes from pull request titles, has been removed.
- Standardized release bump labels and now reject pull requests with missing or conflicting release intent.
- The changelog check now counts only newly added news fragments, so editing an existing fragment no longer satisfies it. The check's `pull_request` trigger is disabled, so it does not run on pull requests yet.

## [Infrahub Sync - v2.0.1](https://github.com/opsmill/infrahub-sync/tree/2.0.1) - 2026-09-11

### Changed

- infrahub-sync no longer installs the `infrahub-sdk[all]` extra. It declares `jinja2`, `pyyaml`
  and `typer` directly, which are the only packages it used from that extra, so a plain install
  pulls fewer unrelated packages. infrahub-sdk 1.23.2 is the tested version; the supported range
  stays `>=1.17,<2` so infrahub-sync can be paired with the SDK release an Infrahub server needs.

### Fixed

- A plain `pip install infrahub-sync` now includes `requests` and `urllib3`, which product code
  imports but which previously arrived only through the `dev` extra. `packaging`, `pydantic` and
  `typing-extensions` are declared directly instead of relying on other packages to bring them. The
  `netutils` and `pyarrow` lower bounds now match the oldest versions that work on Python 3.13.
  The locked and tested diffsync is now 2.2.3; the previously locked 2.2.2 was yanked upstream.
- Apply source and owner lineage to relationship edges added or changed during an
  Infrahub destination update.
- Fixed NetBox interface synchronization failing for tagged and tagged-all L2 modes.
  NetBox q-in-q mode is explicitly refused because the example destination schema cannot
  represent it; malformed non-null modes also fail contextually at the transform boundary.
- Fixed generated DiffSync model annotations for schemas read from the Infrahub API.
  Optional attributes and many relationships are annotated and defaulted correctly again,
  and string attribute defaults are now emitted as Python literals, so defaults containing
  quotes, newlines or backslashes stay valid Python and keep their exact schema value.

### Housekeeping

- Development tools declared without a lower bound now have one, so a lowest-version dependency
  resolution can no longer select releases that predate Python 3. The `typer-cli` floor matters
  most: older releases pull `typer-slim`, which shadows the real `typer` package and breaks the CLI.
