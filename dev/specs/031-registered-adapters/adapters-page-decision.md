# Decision: the Adapters page of the web interface (2026-12-01)

An administrator installs and updates adapters from the CLI only. The product owner asked for the same in the web
interface: install an adapter, update one, and add the Git repositories that adapters come from, without leaving
the page. Two rounds of prototypes were compared on 2026-12-01; the product owner chose "Sources on the side"
with a source name computed from the repository address, and approved it ("Lgtm").

The prototype was a throwaway page (`frontend/proto/adapters.html`, `frontend/src/proto/adapters/`) with simulated
Sync API answers. It is removed once the real page passes the same journeys.

## What was chosen: "Sources on the side"

- A side column lists where adapters come from:
    - "All adapters", with the count of adapters;
    - "Sync image": the adapters that ship with the image;
    - each adapter source (a Git repository saved with `POST /api/adapter-sources`), with "public" or "token set";
    - "Uploaded files": prebuilt files and source archives;
    - "+ Add a source", for an administrator.
- Choosing an entry filters the list of adapters and shows what the entry is:
    - a source shows its address, its access and its adapter count, and "Install from <source>";
    - "Uploaded files" shows a drop area for a `.zip`;
    - "Sync image" says that its adapters are updated from the OpsMill repository or with a release file.
- On a phone the column becomes a row of choices that scrolls sideways.

Parts adopted with it, from both rounds:

- **Update on each adapter row.** It reuses the adapter's own source and directory, and fills in the tag up to the
  version, so the administrator types only the version:
    - an adapter of an adapter source: the same source and directory, and its last tag without its version, for
      example `servicenow-cmdb/v` from `servicenow-cmdb/v0.14.0-rc.3`;
    - an adapter of the Sync image: the OpsMill repository at `adapters/<name>/`, the format of
      `trigger-adapter-release.yml`, or the release file of an adapter release, for a site with no network;
    - an adapter of a file: a drop area for the next `.zip`.
- **A saved source opens its install.** After "Save the source", the new source is selected and its install form
  is open, so adding a repository and installing from it is one journey on one page.
- **"Add the OpsMill repository"** in one press, when no source has the address of the OpsMill repository.
- **The page reads each `.zip` before it sends it**, so the administrator does not say whether a worker must build it:
    - `pyproject.toml` and `uv.lock` at the root: a source archive, built by a worker (`POST /api/adapters/install/source`);
    - `*.dist-info` directories at the root: a prebuilt file, installed as it is (`POST /api/adapters/install/file`);
    - neither, or no `infrahub-sync-adapter.json`: refused under the drop area, before any request.

  The page also shows the name and version of `infrahub-sync-adapter.json` and the version it replaces. The
  members are those of [contracts/adapter-file.md](contracts/adapter-file.md), "The source archive" and "The archive".
- **Check first, or install without a check.** A `.zip` is checked as soon as it is read. An adapter source offers
  "Check" and "Install without a check", because its check runs as a job on a worker.
- **A prebuilt file under a reserved name** is refused first; the refusal offers the explicit choice "Install
  <name> from this file under its reserved name", which sends `allow_reserved_name=true` (decision of 2026-12-01,
  T181).
- **A build shows as a timeline**: waiting for a worker, building, installing, with the times the build job
  records: its request, the start of the build, and its end for the install stage.
- **The review and the forms open in the list, above the first row**, with the left line of the credential form
  of spec 027. Escape cancels.

### The name of a new adapter source

The name is filled in from the address, and the administrator can change it before saving. The API has no rename,
so the hint says that the name cannot be changed later. The rule:

- the organization (the first part of the path) and the repository (the last part, without `.git`), joined with `-`;
- lower case; each run of characters other than letters and digits becomes one `-`, and none is kept at either
  end;
- a name that does not start with a letter starts with `repo-`;
- a name that is taken gets `-2`, then `-3`.

| Address | Name |
| --- | --- |
| `https://github.com/Acme/repo-x.git` | `acme-repo-x` |
| `https://gitlab.com/acme/network/sync-adapters/` | `acme-sync-adapters` |
| `https://github.com/opsmill/infrahub-sync` | `opsmill-infrahub-sync` |
| `https://git.example.com/42net/Adapters_Repo.git` | `repo-42net-adapters-repo` |

The product owner proposed the rule ("Acme/repo-x become acme-repo-x or similar") and approved this version.

**The CLI computes the name the same way.** `infrahub-sync adapters sources create --address URL` without `NAME`
computes the name with this rule, adds `-2` or `-3` to a name that is taken, and prints the name it used. The
Sync API still requires the name. Decided by the product owner on 2026-12-01: fix the CLI as well. One table of
examples, `tests/fixtures/adapter_source_names.json`, tests the CLI and the page.

## What was rejected

Round 1, organized around the three install routes:

- "In the list" (one form above the first row, with a source choice): not chosen. The product owner kept its look
  for the chosen page ("i like the in the list menu visual").
- "Install page" (a page of its own with steps): not chosen; reason not given.
- "Drop and check" (a drop area, then a check, then the install): preferred first, as "the closest to the
  configuration system we added". Its problem: "we are merging archive and build, so we do not know if we need to
  build from it or not". The page now reads the `.zip` to decide.
- "Drop and check+" (Drop and check with an "Install adapter" button): "the choose a zip file make the drop area
  useless", and then: "Not happy with the drop and button system [...] for the source system we need to allow
  adding source without changing menu [...] It's not fluid enough. Think from a user journey and not just from the
  cli / api endpoint".

Round 2, organized around the journeys:

- "By source" (the list grouped by origin, each group with its own install): not chosen; reason not given.
- "Where from?" (one "Install adapter" button that first asks where from): not chosen; reason not given.
- What the product owner gave up with the chosen version: "We loose the option to add from the all adapter list,
  but it's better for the rest."

## Open items

| Item | Current default |
| --- | --- |
| An "Install adapter" button on "All adapters" that asks where from (the cards of "Where from?") | Not added; offered, not answered. |
| The reason of a check | A check sends the reason typed so far, or the fixed text "Check from the web interface before an install" when none is typed; the reason of the install is required. *Changed on 2026-12-08 by the product owner:* the reason is optional; a check and an install send `null` when none is typed. |
| Changing the token of a source, or deleting a source | Not designed in the prototype. |
| The package index setting (`GET` and `PUT /api/adapter-package-index`) | Not designed in the prototype. Closed on 2026-12-02: the setting is removed from the Sync API. |
| History, activation of a kept version, removal of a version | Not designed in the prototype. |

## Change of 2026-12-02: prebuilt-only mode

The product owner decided on 2026-12-02 that source builds are deployment configuration ([spec.md](spec.md),
second session of 2026-12-02). When the Sync API sets `INFRAHUB_SYNC_SOURCE_BUILDS=false`, `GET /api/me` answers
`source_builds: false`, and the page installs only prebuilt files (FR-090a,
[contracts/web-interface.md](contracts/web-interface.md), "Prebuilt-only mode"):

- "Install from <source>" is hidden on every adapter source;
- "+ Add a source" is hidden in the side column, and `entry=add` shows "All adapters";
- the drop area accepts only a prebuilt file, and refuses a source archive before any request with "Building from
  source is turned off on this deployment";
- Update on a row offers only a `.zip`, also for an adapter of an adapter source or of the Sync image.
