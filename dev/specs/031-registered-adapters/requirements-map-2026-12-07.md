# Requirements map of specification 031, 2026-12-07

Written on 2026-12-07. It lists each functional requirement and success criterion of [`spec.md`](./spec.md) after
the rewrite for the sessions of 2026-12-05 and 2026-12-07, with its status and the decision or answer that it
follows. "Decision N" is a decision of the session of 2026-12-05. "Question N" is the question of
[`handoff-2026-12-05.md`](./handoff-2026-12-05.md) that an answer of the session of 2026-12-07 settles. The
product owner decided the sessions and did not review this map, the user stories or the success criteria.

The statuses mean:

- kept: the text is unchanged, or changed in wording only with no new rule;
- changed: the identifier stays and the text changes, marked "Changed on 2026-12-07" in the specification;
- removed: the identifier stays as one line that gives the reason;
- new: the identifier is new on 2026-12-07.

The uv workspace, `genericrestapi` as a member and the member rule of the lock check are outside this
specification, in [`brief-adapters-workspace.md`](./brief-adapters-workspace.md).

## Counts

- Functional requirements: 130 identifiers, of which 26 kept, 58 changed, 34 removed and 12 new. The 118 identifiers
  before the rewrite are all present.
- Of the removed functional requirements, 11 were already removed on 2026-11-30 and stay as they were: FR-018, FR-019,
  FR-033, FR-035, FR-036, FR-037, FR-038, FR-039, FR-039a, FR-040, FR-041.
- Success criteria: 23 identifiers, of which 5 kept, 11 changed, 3 removed and 4 new.

## Functional requirements, in the order of the specification

| Identifier | Status | Reason |
| --- | --- | --- |
| FR-001 | changed | Every maintained adapter, the Infrahub adapter and `genericrestapi` included, is a project of `opsmill/infrahub-sync-adapters` (decision 5, questions 6 and 8). |
| FR-002 | changed | The whole Infrahub module leaves the Sync package (question on how much of the Infrahub module moves). |
| FR-003 | kept | Configuration names do not change. |
| FR-004 | changed | The lock names the libraries; the image carries no adapter (decisions 2 and 9). |
| FR-005 | changed | `genericrestapi` is a workspace member that the install copies; the member rule is in the workspace brief (questions 8 and 19). |
| FR-006 | kept | `infrahub_sync/provided_libraries.json` stays the published list (question 21). |
| FR-007 | changed | The declaration is in the adapter directory, not in an adapter file (decision 2). |
| FR-008 | changed | Wording: stored source and installed directory in place of the adapter file (decision 2). |
| FR-009 | kept | Not affected. |
| FR-010 | kept | Not affected. |
| FR-011 | changed | The Infrahub adapter is installed and states the role `destination` (question 6). |
| FR-012 | kept | Not affected. |
| FR-013 | changed | An install takes an adapter source only, and records the commit and the address (decision 2, question 7). |
| FR-014 | changed | Same checksum makes the version active again and stores its source again (question 10). |
| FR-015 | changed | Checks of the source and the lock; reserved name and file platform removed; four library cases, the fourth from the code (decision 8, question 21); one check not known; locked files checked for both processor types (question on the version ranges of locked libraries). |
| FR-016 | changed | Origin is the adapter source or `start`; worker readiness and pending installs added; kept versions removed (questions 7, 11, 13). |
| FR-017 | changed | Activation and removal of a kept version removed; `manage-adapters` permission named (decision 7, questions 9 and 10). |
| FR-018 | removed | Removed on 2026-11-30, unchanged. |
| FR-019 | removed | Removed on 2026-11-30, unchanged. |
| FR-020 | removed | Reserved names removed (decision 8); the migration uses the address and directory (question 17). |
| FR-021 | changed | Audit of installs by an account, bootstrap and the migration, and of removals by the expiry task (questions 10 and 14). |
| FR-022 | kept | Not affected. |
| FR-022a | kept | Not affected. |
| FR-022b | changed | `infrahub` and `genericrestapi` are installed adapters and are recorded (questions 6 and 8). |
| FR-023 | changed | A run records the commit SHA and the SHA-256 of the lock, for the Infrahub adapter too (questions 6 and on the stored source removal). |
| FR-024 | kept | Not affected. |
| FR-024a | changed | Activation removed from the wording (decision 7). |
| FR-025 | kept | Not affected. |
| FR-026 | changed | The Infrahub adapter is loaded; verify, apply and resume use the plan's version (question on verify, apply and resume). |
| FR-026a | kept | Not affected. |
| FR-026b | kept | Not affected. |
| FR-026c | changed | Activation removed as a repair (decision 7). |
| FR-027 | changed | A run checks the digest against the manifest and the four library cases (questions 4 and 21); reads the requirements stored at install (question on the version ranges of locked libraries). |
| FR-028 | kept | Wording only: adapters in place of adapter files. |
| FR-029 | kept | Not affected. |
| FR-030 | changed | A run may install from the package index; runs and pre-heat never contact Git (decision 11, question 2). |
| FR-030a | changed | One disk volume that allows execution replaces the tmpfs of 512 MiB (question 13). |
| FR-030b | changed | Loading steps are install, digest check and import (questions 4 and 13). |
| FR-030c | changed | Manifest built in scratch and published by atomic rename; eviction of inactive, unleased versions only (questions 4 and 13). |
| FR-030d | changed | Wording: directory of installed versions. |
| FR-030e | kept | Not affected. |
| FR-030f | kept | Not affected. |
| FR-031 | changed | Bootstrap registers `opsmill/infrahub-sync-adapters` and installs the Infrahub adapter (question 6, decision 4). |
| FR-032 | changed | Start rule of the image replaced by the migration of official adapters that `version_causes` refuses (decision 14, question 17). |
| FR-032a | changed | List in the Sync Python package with name, address, directory, tag and commit SHA (questions 5 and 18). |
| FR-033 | removed | Removed on 2026-11-30, unchanged. |
| FR-034 | changed | Report of a newer kept version removed; pending installs added (decision 7, question 11). |
| FR-034a | changed | Health check adds worker readiness and pre-heat errors (questions 11 and 13). |
| FR-035 | removed | Removed on 2026-11-30; wording no longer names the activation. |
| FR-036 | removed | Removed on 2026-11-30, unchanged. |
| FR-037 | removed | Removed on 2026-11-30, unchanged. |
| FR-038 | removed | Removed on 2026-11-30; note that FR-056 is removed too. |
| FR-039 | removed | Removed on 2026-11-30, unchanged. |
| FR-039a | removed | Removed on 2026-11-30, unchanged. |
| FR-040 | removed | Removed on 2026-11-30, unchanged. |
| FR-041 | removed | Removed on 2026-11-30, unchanged. |
| FR-041a | changed | Activation removed; the migration added (decision 7, decision 14). |
| FR-042 | removed | No kept versions (decision 7, question 10); the expiry task removes stored sources (FR-096). |
| FR-043 | removed | The message named `adapters activate` (decision 7); whether `adapters remove` stays is not known. |
| FR-044 | changed | Follows the removal by the expiry task (question on the stored source removal). |
| FR-045 | removed | `adapters build` removed (decision 2). |
| FR-046 | removed | The build command removed (decision 2). |
| FR-047 | changed | Tag `<name>/v<version>` of `opsmill/infrahub-sync-adapters`; no PyPI and no release file (decisions 2 and 5, question 15). |
| FR-048 | changed | `activate` and `build` removed (decisions 2 and 7); whether `remove` stays is not known. |
| FR-048a | changed | The lock is written by a workflow of `opsmill/infrahub-sync-adapters` (question 21). |
| FR-051 | changed | The active version is the most recent install (decision 7, question 10). |
| FR-052 | kept | Not affected. |
| FR-053 | changed | Names the checks of the install in place of those of an adapter file. |
| FR-054 | kept | Not affected. |
| FR-055 | changed | Activation, archive, prebuilt file, check job and prebuilt-only mode removed; whether `--check` stays is not known. |
| FR-056 | removed | `adapters activate` removed (decision 7, question 10). |
| FR-057 | changed | History of installs by an account, bootstrap and migration, with actor `start` (question 14). |
| FR-058 | removed | Five kept files replaced by the expiry task and the pre-heat eviction (questions 13 and on the stored source removal). |
| FR-059 | kept | Not affected. |
| FR-060 | removed | `adapters install DIRECTORY` removed (question 7). |
| FR-061 | changed | The directory is required; Git is the only way (question 7). |
| FR-062 | changed | The Sync API fetches during the request; no job (decision 1, question 2). |
| FR-063 | removed | Prebuilt adapter file removed (decision 2). |
| FR-064 | changed | No code runs during the fetch, the install on a worker or the pre-heat (decisions 1 and 2). |
| FR-065 | changed | Wheels checked by `uv --require-hashes` from the index of the sync workers (question on the alpha branch); a library with no wheel fails the install request (question on the version ranges of locked libraries). |
| FR-066 | changed | Build index setting removed from the message; the `ipfabricsync` index is not known. |
| FR-067 | changed | Install copies the adapter and members as files; prebuilt file removed (question 19). |
| FR-067a | removed | The build process removed (decision 1). |
| FR-067b | removed | No adapter file is produced (decisions 1 and 2). |
| FR-073 | changed | Environments of `uv` on workers and the Sync API, and of `git` in the Sync API (questions 2 and 12). |
| FR-073a | changed | The Sync API and sync workers read the proxy and certificates (question 2). |
| FR-074 | removed | No build job (decision 1). |
| FR-075 | changed | Refused by the Sync API when it reads the lock; workspace members per the brief (questions 2 and 19). |
| FR-068 | changed | Sync workers and the Sync API read the same index address, additional indexes, netrc file and proxy (question 12, question on the alpha branch, question on the package index settings of the Sync API). |
| FR-068c | removed | The build worker removed (decision 1). |
| FR-068a | removed | `INFRAHUB_SYNC_SOURCE_BUILDS` removed (question 9). |
| FR-068b | removed | `source_builds` removed (question 9). |
| FR-069 | changed | The token never leaves the Sync API (question 2). |
| FR-072 | changed | Build job clause removed; deletion rule not known. |
| FR-072a | kept | Not affected. |
| FR-084 | changed | Side column filters by adapter source only. |
| FR-085 | changed | `.zip` upload, image row and build job follow-up removed (question 7, decisions 1 and 9). |
| FR-086 | removed | `.zip` reading removed (question 7). |
| FR-087 | changed | "Add the OpsMill repository" saves `opsmill/infrahub-sync-adapters`; prebuilt-only mode removed (decision 5). |
| FR-088 | removed | No build job on the page (decision 1). |
| FR-089 | removed | Reserved name choice removed (decision 8). |
| FR-090 | kept | Not affected. |
| FR-090a | removed | Prebuilt-only mode removed (question 9). |
| FR-076 | changed | The Sync package holds no adapter; `genericrestapi` leaves it (question 8). |
| FR-077 | removed | No PyPI publication (decision 5). |
| FR-079 | kept | `git` and `uv` stay in the runtime image. |
| FR-081 | removed | One build code of an adapter file removed (decisions 1 and 2). |
| FR-082 | removed | No image or CI build of `ipfabricsync` (decisions 2 and 9); the worker index for it is not known. |
| FR-070 | kept | Not affected. |
| FR-071 | changed | Label of `activate` removed (decision 7); whether `remove` stays is not known. |
| FR-083 | removed | The development package index served adapter packages, which are not published (decision 5). |
| FR-049 | kept | Historical, done; a note points to FR-100. |
| FR-049a | kept | Historical, done; a note points to FR-100. |
| FR-049c | kept | Historical; a note points to FR-100. |
| FR-049b | changed | The principle III part of record 0064 is replaced (question 8). |
| FR-050 | kept | Not affected in its wording. |
| FR-078 | changed | Author guide for the Git-only install; extension of a maintained adapter not known. |
| FR-080 | changed | Operator documentation of the Sync API egress, the index, the netrc, the volume and the SBOM (decisions 1 and 4, questions 2, 12, 13, 20; the known risk of FR-092). |
| FR-091 | new | Stored source in PostgreSQL in one transaction, with a size limit (question 3). |
| FR-092 | new | The Sync API installs and pre-heats the Infrahub adapter for branch review, as an accepted and documented risk (questions on the Infrahub module and on the Infrahub adapter in the Sync API). |
| FR-093 | new | Verify, apply and resume use the Infrahub adapter version of the plan (question on verify, apply and resume). |
| FR-094 | new | Pre-heat on `LISTEN`/`NOTIFY`, at start and after reconnection; install by a run (decision 11, question 16). |
| FR-095 | new | Worker readiness and last pre-heat error (question 13). |
| FR-096 | new | The expiry task removes stored sources of inactive, unused versions (decision 12, question on the stored source removal). |
| FR-097 | new | A start that cannot reach Git or the index continues and retries (question 11). |
| FR-098 | new | Four steps of a Sync release, the CI check of the list, and the four refusal cases of a run (question 21; the fourth case from the code). |
| FR-099 | new | Removal of the parts of the earlier model (decisions 1, 2, 7, 8, 9, questions 2, 7, 9). |
| FR-100 | new | Amendments of constitution principles III and VI (questions 6 and 8; handoff of 2026-12-05). |
| FR-101 | new | The Sync API reads the metadata of each locked wheel during the install, stores the requirements, and checks both processor types (question on the version ranges of locked libraries); the metadata file is checked against the hash that the index gives (question on how the metadata is trusted). |
| FR-102 | new | A worker compares the METADATA of installed wheels with the stored requirements; a mismatch refuses the version on that worker as a pre-heat error (question on how the metadata is trusted). |

## Success criteria

| Identifier | Status | Reason |
| --- | --- | --- |
| SC-001 | kept | Still true with an install from Git. |
| SC-002 | kept | Not affected. |
| SC-003 | changed | Bootstrap installs the Infrahub adapter; the source adapter needs one install (question 6, decision 4). |
| SC-004 | changed | Commit SHA and lock SHA-256, for the Infrahub adapter too. |
| SC-005 | changed | Stored source SHA-256 and directory manifest (question 4). |
| SC-006 | changed | Conflicts reported by the install, the start or the release CI check (question 21). |
| SC-007 | changed | Zero adapters in the Sync package (decision 9, question 8). |
| SC-008 | changed | Time for a pre-heated version only; time of an install by a run is not known. |
| SC-009 | kept | Not affected. |
| SC-010 | changed | Install from an adapter source at a tag (question 7). |
| SC-011 | removed | No activation and no site without network (decisions 4 and 7). |
| SC-012 | changed | After the install and the pre-heat, not after a build. |
| SC-013 | changed | Installs and pre-heats; the token stays in the Sync API (question 2). |
| SC-014 | kept | Not affected. |
| SC-015 | kept | Not affected. |
| SC-016 | removed | Reserved names removed (decision 8). |
| SC-017 | changed | `.zip` refusal removed (question 7). |
| SC-018 | changed | The Sync API and a sync worker, not the build worker. |
| SC-019 | removed | Prebuilt-only mode removed (question 9). |
| SC-020 | new | Pre-heat on the notification and after reconnection (question 16). |
| SC-021 | new | CI refuses a release whose list fails `version_causes` (question 21). |
| SC-022 | new | A start that cannot reach Git completes (question 11). |
| SC-023 | new | The migration never replaces an adapter from another address (question 17). |
