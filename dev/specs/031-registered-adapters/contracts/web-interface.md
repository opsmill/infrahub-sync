# Web interface contract: Adapters page

Revised on 2026-12-07 for the Git-only model ([spec.md](../spec.md), FR-084 to FR-090a; records 0067 to 0070).
An install always names an adapter source, a tag or a full commit, and a directory (FR-061). The upload of a `.zip`,
the build job, prebuilt-only mode, the reserved-name choice and the entries of the Sync image and of uploaded files
are removed (FR-084 to FR-090a, FR-099). The sections that describe them stay below as history, marked "removed".
These points are not known in the sources, and this contract does not decide them:

- how the page shows the number of sync workers that have each version ready, and a pending install or migration
  with its cause (FR-016, FR-095, FR-097): the fields of the API and the layout;
- whether the page offers an administrator a control to start the install of the version that the list of
  maintained adapters names, after a start could not install it (FR-097), and which control;
- whether the check of an install (`check`, FR-055) stays, on the page or in the API;
- whether a control to remove a version stays (FR-043, FR-071);
- the message of a refusal for a stored source over the size limit (FR-091), and of the other new causes.

Decision of 2026-12-01: "Sources on the side" ([adapters-page-decision.md](../adapters-page-decision.md),
FR-084 to FR-090, SC-017). The page calls the routes of [http-api.md](./http-api.md). The open items of the
decision record stay out: no "Install adapter" button on "All adapters", no change of the token of a source, no
deletion of a source, no package index setting, no history, no activation and no removal of a version. The
package index setting is removed from the Sync API on 2026-12-02 (second session of [spec.md](../spec.md)). The
prebuilt-only mode of that session is removed on 2026-12-07 (see "Prebuilt-only mode (removed)").

## Navigation and address

*Changed on 2026-12-07 (FR-084, FR-088, FR-099): the entries `entry=image` and `entry=files` and the parameter
`build` are removed.*

- "Adapters", between "Schedules" and "Credentials", for every signed-in account.
- `/adapters` shows "All adapters". The search parameters keep what is selected, so a link and a reload open the
  same view:
    - `source=<name>`: the adapter source `<name>`;
    - `entry=add`: "Add a source". A separate key from `source`. `source` wins when both are set.
- An unknown `entry` value is ignored.

## Reads

*Changed on 2026-12-07 (FR-068b, FR-088): `source_builds` of `GET /api/me` and the read of a build job are removed.*

- `GET /api/me` for the administrator level.
- `GET /api/adapters`, every page of the cursor, re-read every 10 seconds.
- `GET /api/adapter-sources`, for an administrator only. The page never requests it for another account (FR-090).
  When it fails, the page says "The adapter sources cannot be read" with "Try again", and no source offers an
  install.

## The side column

*Changed on 2026-12-07 (FR-084): the side column filters the list by adapter source only. The entries "Sync image"
and "Uploaded files" are removed.*

A list of buttons; the selected one has `aria-current`. On a narrow screen it is one row of choices that scrolls
sideways, each at least 44 px high on touch.

- "All adapters", with the count of adapters.
- One entry for each adapter source, its name in monospace, with "Git repository · token set" or "Git repository ·
  public" and the count of adapters whose active version names it. The OpsMill repository comes first, the others
  by name.
    - For an administrator: the items of `GET /api/adapter-sources`, plus each name that an active version names
      but that is not saved any more, with "not saved". That entry has no install.
    - For another account: the names and addresses that `active.source` of `GET /api/adapters` holds, with "Git
      repository", since the token state is not known.
- "+ Add a source", for an administrator only.

An adapter with no active version is listed under "All adapters" only.

## The heading of each entry

*Changed on 2026-12-07 (FR-084, FR-085, FR-099): the headings of "Sync image" and "Uploaded files" and the drop area
of a `.zip` are removed. The new text of the heading of "All adapters" is not known; the earlier text named a `.zip`
file.*

- "All adapters": the earlier text was "Choose where to install from on the side: an adapter source, or a .zip
  file."
- An adapter source: its name, then its address, its access ("token set" or "public, no token") and its count of
  adapters, and, for an administrator, the button "Install from <name>".

## The list

*Changed on 2026-12-07 (FR-016, FR-084, FR-085): every active version comes from an adapter source, so the origins
"from the Sync image", "prebuilt file", "prebuilt file under a reserved name" and "source archive" are removed. A
start records the actor `start`. The report of a newer version added by a start (`newer_maintained_version`) is
removed with the kept versions (FR-034). How the row shows the number of sync workers that have the version ready
(FR-095) and a pending install or migration with its cause (FR-097) is not known.*

One row for each adapter of the entry, by name:

- the name;
- the active version, then the source of the entry "All adapters" (the adapter source name), then where it comes
  from: "tag <reference> in <directory>";
- "installed <time> by <account>", as the API returns the account name, or by `start` for an install by bootstrap
  or by the migration; the exact text for `start` is not known;
- the count of configurations whose source names the adapter;
- the number of sync workers that have the active version ready, and a pending install or migration with its
  cause (FR-016). *Decided on 2026-12-07 (T252), not confirmed by the product owner:* no new layout; the build and
  zip panels are removed, and the readiness is one more part of the line that holds the count of configurations:
  "ready on <n> sync workers" ("1 sync worker" for one). The pending install is shown in the same line by the step
  that stores it (T267). *Recorded on 2026-12-07 (T257, chunk 11):* after the readiness, "pending migration to
  <version>: <cause>" or "pending install of <version>: <cause>";
- "Update", for an administrator.

An empty entry says "No adapter installed from this source yet." (an adapter source) or "No adapter here yet."

## The forms in the list

*Changed on 2026-12-07 (FR-085, FR-088): the review of a `.zip` and the build job are removed.*

A form opens in the list, above the first row, with the left line of the credential
form of spec 027. The update of a row opens under that row. When it opens, the focus moves to its first field, or
to its title on a touch screen. Escape cancels while nothing is sent or running, and the focus returns to the
control that opened it.

### Add a source (`entry=add`)

*Changed on 2026-12-07 (FR-087): the OpsMill repository is `https://github.com/opsmill/infrahub-sync-adapters`, in
place of `https://github.com/opsmill/infrahub-sync`. On a new deployment, bootstrap registers it already (FR-031).*

- "Add the OpsMill repository", shown when no adapter source has the address of the OpsMill repository. One press
  sends `POST /api/adapter-sources` with the address `https://github.com/opsmill/infrahub-sync-adapters`, the
  computed name and no token. Whether the repository still needs a token when the page saves it is not known: the
  sources say that it becomes public after the tests, and not when (record 0067).
- "Repository address": HTTPS only; the address cannot be changed later.
- "Name": filled in from the address while the administrator has not typed in it; "Filled in from the address:
  organization and repository. Change it now if you want; it cannot be changed later."
- "Access": "Private: needs a token" or "Public repository, no token". "Token" is a password input. The page clears
  it after each answer, logs it nowhere and shows it on no page.
- "Save the source" sends `POST /api/adapter-sources` with `{name, address, token}` and a new `Idempotency-Key`.
  After `201`, the new source is selected (`source=<name>`) with its install form open.
- Checked before sending: the name matches `^[a-z][a-z0-9-]{0,62}$` and is not taken; the address is HTTPS with a
  host and a path, and no user, query or fragment; a token is typed for a private repository.

### The name of a new adapter source

- The organization (the first part of the path) and the repository (the last part, without `.git`), joined with
  `-`; one part alone when they are the same.
- Lower case; any run of characters other than a letter or a digit becomes one `-`, with no `-` at either end.
- A name that does not start with a letter starts with `repo-`. The name is cut to 60 characters.
- A name that is taken gets `-2`, then `-3`.

| Address | Name |
| --- | --- |
| `https://github.com/Acme/repo-x.git` | `acme-repo-x` |
| `https://gitlab.com/acme/network/sync-adapters/` | `acme-sync-adapters` |
| `https://github.com/opsmill/infrahub-sync` | `opsmill-infrahub-sync` |
| `https://github.com/opsmill/infrahub-sync-adapters` | `opsmill-infrahub-sync-adapters` |
| `https://git.example.com/42net/Adapters_Repo.git` | `repo-42net-adapters-repo` |

### Install from an adapter source

*Changed on 2026-12-07 (FR-061, FR-062, FR-085): the directory is required, and the Sync API answers the install in
its request, with no build job. Whether "Check" stays is not known (FR-055).*

- "Tag or commit" (a tag or a full commit) and "Directory" (the adapter project in the repository; required). The
  help text of "Directory" is not known; the earlier text said "empty for the root".
- "Install" needs the reason and sends `POST /api/adapters/install/adapter-source`. The Sync API fetches the source
  from Git, checks it and stores it during the request (FR-062), and the page shows the answer of the install in
  place of the form (see "Answers and messages").
- The body is `{adapter_source, reference, directory, reason}`. Whether it keeps `check` is not known.
- *Changed on 2026-12-08 by the product owner:* the reason is optional. "Install" and "Install without a check" send
  the reason typed, or `null` when none is typed. A check sends the reason typed so far, or `null`, and no longer
  sends the fixed text "Check from the web interface before an install". The install after a check starts with
  the reason that the check sent.
- Earlier text, kept as history: "Check" sent the same route with `check: true`, "Install without a check" sent
  `check: false`, and both answered `202` with a build job that the page followed.

### Update of a row

*Changed on 2026-12-07 (FR-085, FR-099): every adapter comes from an adapter source. The update of an adapter of the
Sync image, of a file or of a source archive, and the drop area of the next `.zip`, are removed.*

- An adapter of a saved adapter source: the install form of that source, with its directory and its last tag
  without the version, for example `servicenow-cmdb/v` from `servicenow-cmdb/v0.14.0-rc.3` and `adapters/netbox/`
  from `adapters/netbox/1.5.0`. A tag that is a commit of 40 hexadecimal characters, or whose last part is not a
  version, gives an empty tag. The form refuses the tag as filled in. For a tag of
  `opsmill/infrahub-sync-adapters`, which has the form `<name>/v<version>` (FR-047), the form fills in `<name>/v`,
  so the administrator types only the version (FR-085).
- An adapter of an adapter source that is not saved any more, or with no active version: what "Update" offers is
  not known. Earlier, it opened the drop area of the next `.zip`.

### The reading of a `.zip` (removed)

*Removed on 2026-12-07 (FR-086, FR-085, FR-060, record 0067): an install no longer takes a `.zip` file. The text
below is kept as history.*

The page reads the central directory of the `.zip` and the member `infrahub-sync-adapter.json` (stored or
deflated), with no request. The root members decide:

- `pyproject.toml` and `uv.lock`: a source archive, "A worker builds it, then Sync installs the result.";
- a `*.dist-info/` directory: a prebuilt file, "Sync installs it as it is.";
- otherwise the file is refused under the drop area, with one of:
    - "<file>: This file is not a .zip archive, or its list of members cannot be read.";
    - "<file>: This .zip holds no infrahub-sync-adapter.json at its root, so it is neither an adapter file nor a
      source archive.";
    - "<file>: This .zip holds neither *.dist-info directories (an adapter file) nor pyproject.toml with uv.lock (a
      source archive) at its root.";
    - "<file>: infrahub-sync-adapter.json cannot be read as JSON." or "<file>: infrahub-sync-adapter.json names no
      adapter name or no version.";
- two files at once: "Drop one file at a time."

### The review of a `.zip` (removed)

*Removed on 2026-12-07 (FR-085, FR-086, FR-089, record 0067): an install no longer takes a `.zip` file, and the
reserved names and the choice "under its reserved name" are removed. The text below is kept as history.*

- "Install <name> <version>", with the file name, its size and its member count, the kind and the root members
  that decided it, and the active version it replaces, or "none: this is the first version of the adapter".
- The check starts as soon as the `.zip` is read, with the reason "Check from the web interface before an
  install": `POST /api/adapters/install/file` or `/install/source` with the bytes of the `.zip` as the body,
  `Content-Type: application/zip`, the query `reason` and `check=true`, and a new `Idempotency-Key`.
- After the check: "Reason" (required, 1 to 512 characters) and "Install <name> <version>", or "Install <name>
  <version> anyway" when a configuration would not be valid, which sends the same route with `check=false` and a
  new key. A prebuilt file answers `201` or `200`; a source archive answers `202` with a build job, and the page
  sets `build`.
- A prebuilt file refused with `adapter-name-reserved` for a name other than `infrahub` and `genericrestapi`: the
  page shows the refusal and the checkbox "Install <name> from this file under its reserved name", with "Sync
  cannot tell where the file comes from. Choose this only for a file you took from an OpsMill adapter release. The
  history of the adapter records the choice." Selecting it sends the check again with `allow_reserved_name=true`
  and a new key; the install keeps the option.

## Build job (removed)

*Removed on 2026-12-07 (FR-088, FR-062, record 0067): there is no build job. The Sync API answers the install in its
request. The text below is kept as history.*

- The stages as a timeline, with `aria-live` on the stage: "Waiting for a worker", "Building" ("Reading the
  project" for a check), "Installing" ("Checking the configurations" for a check). The stages show the times
  that the build job records: "Waiting for a worker" its request (`requested_at`), "Building" the start of the
  build (`started_at`), and "Installing", which has no start of its own, the end of the job (`ended_at`). The
  running stage shows the time it has taken so far.
- The adapter name and version once the job has read the declaration (`adapter`), and the job identifier.
- `failed`: "The worker could not build the adapter", the message of Sync and the cause code.
- `built`: the answer of `install`, or its refusal (an error envelope) as a refusal.
- A check of an adapter source that ended `built`: "Reason" and "Install <name> <version>", which sends the install
  with the adapter source, the tag and the directory of the job, and a new key. The page then follows the new job.
- The build job is drawn from `GET /api/adapter-builds/{build_job_id}` alone, so a reload shows the same timeline and
  result. It shows above the list in every side entry until "Done" or "Close" removes `build`. While it runs, it
  has no close button.
- After a failed job of an adapter source, "Change the tag" opens the install form of that source with the tag and
  the directory of the job.
- A build job that cannot be read, such as `404 adapter-build-not-found`, shows the error with "Close", so an
  unknown `build` never holds the page.

## Answers and messages

*Changed on 2026-12-07 (FR-014, FR-053, FR-055, FR-085, FR-089): the message of `reserved_name_override` and the
sentence on a worker build are removed. An install of the same name and version with the same checksum makes it
active again (FR-014), so the earlier text "was already active" and "Nothing changed." no longer describes that
answer; its new text is not known. Whether the answers of a check stay is not known (FR-055). The messages of the new
refusals, such as a stored source over the size limit (FR-091), are not known.*

- A check, if it stays: "Check passed: <name> <version> can be installed", "Nothing was installed. It would replace
  <version> as the active version." (or "It would be the first version of <name>.").
- An install: "<name> <version> is active" and "It replaced <version>. Runs that start from now on use it; a run in
  progress keeps <version>.".
- Configurations not valid: "<n> of <validated> configurations would not be valid with <name> <version>" (check) or
  "are not valid" (install), with each configuration as a link to its page, its versions ("version 3 (latest), used
  by nightly") and its finding codes and locations.
- A refusal shows a title, the message of the Sync API and the code with its HTTP status. `adapter-version-exists`
  (FR-014): "<name> <version> is already known with another checksum". The earlier second sentence, "A version
  number names one file. Build the change as a new version, for example with a higher patch number, and install
  that.", names a file and a build; its new text is not known.
- Every answer is announced in the live region.

## Prebuilt-only mode (removed)

*Removed on 2026-12-07 (FR-090a, FR-068a, FR-068b, record 0067): `INFRAHUB_SYNC_SOURCE_BUILDS` and the field
`source_builds` are removed. A deployment that allows no install gives no account the `manage-adapters` permission
(FR-017). The text below is kept as history.*

Added on 2026-12-02 (second session of [spec.md](../spec.md), FR-090a, SC-019). When `source_builds` of
`GET /api/me` is `false`, an administrator installs only prebuilt files:

- No "Install from <name>" in the heading of an adapter source, and no "+ Add a source" in the side column.
  `entry=add` shows "All adapters". The adapter sources still show in the side column and filter the list.
- The drop area accepts a prebuilt file only. A `.zip` that the page reads as a source archive is refused under the
  drop area, before any request, with "<file>: Building from source is turned off on this deployment." The check
  and the install of a prebuilt file are unchanged.
- "Update" on a row opens the drop area of the next `.zip` for every adapter, also an adapter of an adapter source
  or of the Sync image. "From <OpsMill source>" and "Add the OpsMill repository" are not offered.
- A build job named by `build` in the address is still shown, so a job that ended `failed` with
  `adapter-source-builds-disabled` shows its cause; "Change the tag" is not offered.

## Another account

*Changed on 2026-12-07 (FR-090, FR-088): the drop area and the build job are removed.*

- The note "Ask an administrator to install an adapter version." above the list.
- No "Install from", no "Update" and no "Add a source". `entry=add` shows "All adapters".
- The side column is built from the adapter sources that the active versions name, from `GET /api/adapters`
  (FR-090).
- Account names follow the `AGENTS.md` rule for the Sync frontend.
