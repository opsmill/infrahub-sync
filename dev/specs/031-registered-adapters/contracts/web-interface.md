# Web interface contract: Adapters page

Decision of 2026-12-01: "Sources on the side" ([adapters-page-decision.md](../adapters-page-decision.md),
FR-084 to FR-090, SC-017). The page calls the routes of [http-api.md](./http-api.md). The open items of the
decision record stay out: no "Install adapter" button on "All adapters", no change of the token of a source, no
deletion of a source, no package index setting, no history, no activation and no removal of a version. The
package index setting is removed from the Sync API on 2026-12-02 (second session of [spec.md](../spec.md)), and the
page has a prebuilt-only mode (see "Prebuilt-only mode").

## Navigation and address

- "Adapters", between "Schedules" and "Credentials", for every signed-in account.
- `/adapters` shows "All adapters". The search parameters keep what is selected, so a link and a reload open the
  same view:
    - `source=<name>`: the adapter source `<name>`;
    - `entry=image`, `entry=files` or `entry=add`: "Sync image", "Uploaded files" or "Add a source". A separate key
      from `source`, because an adapter source may be named `image` or `files`. `source` wins when both are set;
    - `build=<build_job_id>`: the build job that the page follows (see "Build job").
- Choosing a side entry keeps `build`. An unknown `entry` value is ignored.

## Reads

- `GET /api/me` for the administrator level, and for `source_builds` (FR-068b, second session of 2026-12-02).
- `GET /api/adapters`, every page of the cursor, re-read every 10 seconds.
- `GET /api/adapter-sources`, for an administrator only. The page never requests it for another account (FR-090).
  When it fails, the page says "The adapter sources cannot be read" with "Try again", and no source offers an
  install.
- `GET /api/adapter-builds/{build_job_id}` while `build` is set, every 2 seconds until the state is `built` or
  `failed`. Any account can read it.

## The side column

A list of buttons; the selected one has `aria-current`. On a narrow screen it is one row of choices that scrolls
sideways, each at least 44 px high on touch.

- "All adapters", with the count of adapters.
- "Sync image", with the count of adapters whose active version has `source.kind` `image`.
- One entry for each adapter source, its name in monospace, with "Git repository · token set" or "Git repository ·
  public" and the count of adapters whose active version names it. The OpsMill repository comes first, the others
  by name.
    - For an administrator: the items of `GET /api/adapter-sources`, plus each name that an active version names
      but that is not saved any more, with "not saved". That entry has no install.
    - For another account: the names and addresses that `active.source` of `GET /api/adapters` holds, with "Git
      repository", since the token state is not known.
- "Uploaded files", "Prebuilt files and source archives", with the count of adapters whose active version has
  `source.kind` `file` or `archive`.
- "+ Add a source", for an administrator only.

An adapter with no active version is listed under "All adapters" only.

## The heading of each entry

- "All adapters": "Choose where to install from on the side: an adapter source, or a .zip file."
- "Sync image": "Shipped with this version of Sync. Update one from the OpsMill repository, or with its release
  file."
- "Uploaded files": "Prebuilt files and source archives. The page reads each .zip to tell which." For an
  administrator, the drop area of a `.zip` follows the heading.
- An adapter source: its name, then its address, its access ("token set" or "public, no token") and its count of
  adapters, and, for an administrator, the button "Install from <name>".

## The list

One row for each adapter of the entry, by name:

- the name;
- the active version, then the source of the entry "All adapters" (the adapter source name), then where it comes
  from: "from the Sync image", "tag <reference> in <directory>", "prebuilt file", "prebuilt file under a reserved
  name" or "source archive";
- "activated <time> by <account>", as the API returns the account name, the count of configurations, and "<version>
  added by a start, not active" when `newer_maintained_version` is set;
- "Update", for an administrator.

An empty entry says "No adapter installed from this source yet." (an adapter source) or "No adapter here yet."

## The forms in the list

A form, a review or a build job opens in the list, above the first row, with the left line of the credential
form of spec 027. The update of a row opens under that row. When it opens, the focus moves to its first field, or
to its title on a touch screen. Escape cancels while nothing is sent or running, and the focus returns to the
control that opened it.

### Add a source (`entry=add`)

- "Add the OpsMill repository", shown when no adapter source has the address of the OpsMill repository. One press
  sends `POST /api/adapter-sources` with the address `https://github.com/opsmill/infrahub-sync`, the computed name
  and no token.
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
| `https://git.example.com/42net/Adapters_Repo.git` | `repo-42net-adapters-repo` |

### Install from an adapter source

- "Tag or commit" and "Directory" ("The adapter project in the repository; empty for the root.").
- "Check" sends `POST /api/adapters/install/adapter-source` with `check: true` and the reason typed so far, or
  "Check from the web interface before an install" when none is typed.
- "Install without a check" needs the reason and sends `check: false`.
- Both answer `202` with a build job: the page sets `build` and shows the build job in place of the form.
- The body is `{adapter_source, reference, directory, reason, check}`; `directory` is left out when it is empty.

### Update of a row

- An adapter of a saved adapter source: the install form of that source, with its directory and its last tag
  without the version, for example `servicenow-cmdb/v` from `servicenow-cmdb/v0.14.0-rc.3` and `adapters/netbox/`
  from `adapters/netbox/1.5.0`. A tag that is a commit of 40 hexadecimal characters, or whose last part is not a
  version, gives an empty tag. The form refuses the tag as filled in.
- An adapter of the Sync image: "From <OpsMill source>" (the adapter source whose address is the OpsMill
  repository, at `adapters/<name>/`) or "From a .zip file" (the release file). With no such adapter source, the
  page says so and offers "Add the OpsMill repository" and "Use the release file instead".
- An adapter of a file, of a source archive, of an adapter source that is not saved any more, or with no active
  version: the drop area of the next `.zip`.

### The reading of a `.zip`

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

### The review of a `.zip`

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

## Build job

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

- A check: "Check passed: <name> <version> can be installed", "Nothing was installed. It would replace <version> as
  the active version." (or "It would be the first version of <name>."), and for a source "The libraries are checked
  when a worker builds the file.".
- An install: "<name> <version> is active" and "It replaced <version>. Runs that start from now on use it; a run in
  progress keeps <version>.", or "<name> <version> was already active" and "Nothing changed." when `history_id` is
  null.
- `reserved_name_override`: "Installed under the reserved name <name>. The history records it." (or "It would be
  installed under the reserved name <name>, and the history would record it.").
- Configurations not valid: "<n> of <validated> configurations would not be valid with <name> <version>" (check) or
  "are not valid" (install), with each configuration as a link to its page, its versions ("version 3 (latest), used
  by nightly") and its finding codes and locations.
- A refusal shows a title, the message of the Sync API and the code with its HTTP status. `adapter-version-exists`:
  "<name> <version> is already known with another checksum" and "A version number names one file. Build the change
  as a new version, for example with a higher patch number, and install that."
- Every answer is announced in the live region.

## Prebuilt-only mode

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

- The note "Ask an administrator to install an adapter version." above the list.
- No "Install from", no "Update", no drop area and no "Add a source". `entry=add` shows "All adapters".
- A build job in the address is shown, without the install of a check.
- Account names follow the `AGENTS.md` rule for the Sync frontend.
