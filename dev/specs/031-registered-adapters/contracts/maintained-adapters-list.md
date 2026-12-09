# Contract: the list of maintained adapters in the Sync package

Revised on 2026-12-07 for the Git-only model ([spec.md](../spec.md), sessions of 2026-12-05 and 2026-12-07; records
0067 to 0070). New on 2026-12-07 (FR-031, FR-032, FR-032a, FR-098; records 0068 and 0069).

## What the list replaces

The list replaces `/opt/infrahub-sync/image_adapters.json`, which the image build wrote and which named the adapter
files that the image carried (see [adapter-file.md](./adapter-file.md), "`image_adapters.json` (removed)"). The
Sync image carries no adapter (FR-004, FR-099).

The list is a data file in the Sync Python package, so Sync installed with `pip` carries it too (FR-032a).

## The fields of each listed adapter

For each maintained adapter, the list gives:

- the name;
- the repository address;
- the directory of the adapter in that repository;
- the tag, in the form `<name>/v<version>`, for example `netbox/v1.2.0` (FR-047);
- the full commit SHA.

A start fetches by commit SHA. The tag is recorded for display only, so a tag moved to another commit does not change
what a start installs (FR-032a, record 0068).

*Decided on 2026-12-07 (T265), not confirmed by the product owner:* the list is
`infrahub_sync/maintained_adapters.json`, a JSON document `{"adapters": [...]}`. Each entry is an object with
exactly the text fields `name`, `repository`, `directory`, `tag` and `commit`, and no other field. The list ships
empty until the cut-over of the adapters. The reader is `infrahub_sync/service/maintained_adapters.py`; it refuses a
document of another shape, an entry outside the rules and a name listed twice.

```json
{
  "adapters": [
    {
      "name": "netbox",
      "repository": "https://github.com/opsmill/infrahub-sync-adapters",
      "directory": "adapters/netbox",
      "tag": "netbox/v1.2.0",
      "commit": "0123456789abcdef0123456789abcdef01234567"
    }
  ]
}
```

## What reads the list

- Bootstrap, on a new deployment, registers `opsmill/infrahub-sync-adapters` as an adapter source, then installs the
  Infrahub adapter at the commit that the list names, with no action from the administrator (FR-031, record 0069).
  Until that install succeeds, the deployment refuses every plan and sync with the cause.
- The migration, at each start (FR-032). For each listed adapter, the start installs the listed version only when
  both are true:
    - the active version was installed from the repository address and from the directory that the list names;
    - `version_causes` (`infrahub_sync/service/adapter_health.py`) gives a cause for the active version under this
      Sync release.

  The start validates and warns as an install does (FR-052, FR-053), and records the install in the history with the
  actor `start`. It never replaces an adapter whose active version came from another address or directory, a fork
  included, and never changes an active version that can run.
- A start that cannot reach Git or the package index, or whose install is refused, continues (FR-097). The adapter
  list and the health page show the pending install or migration with its cause. The Sync API tries again at an
  interval, and an administrator can start the install of the listed version. The interval, and the route or command
  that starts that install, are not known.

Whether Sync reports that the list names a newer version than an active version that can run is not known (FR-034).

## How a Sync release updates the list

A Sync release follows four steps (FR-098, record 0068):

1. The release branch fixes `infrahub_sync/provided_libraries.json`.
2. A workflow of `opsmill/infrahub-sync-adapters` locks each adapter again against those versions, runs its tests, and
   tags each adapter whose lock changed.
3. The release pull request updates the list with the new tags and commits. CI checks that `version_causes` gives no
   cause for any listed adapter under the libraries of the release.
4. Sync is published to PyPI and the image is built.

A release whose list fails the check of step 3 cannot be published (SC-021). The name of the CI job is not known.
