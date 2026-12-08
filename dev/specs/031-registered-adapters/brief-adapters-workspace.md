# Brief: one uv workspace for the maintained adapters

Written on 2026-12-07. This brief is the input of its own speckit session, run by another agent. The work it
describes is not part of spec 031 or of [`handoff-2026-12-05.md`](./handoff-2026-12-05.md). The product owner
moved it out of both on 2026-12-07.

## Summary

- Problem: `opsmill/infrahub-sync-adapters` holds ten adapter projects, each with its own `uv.lock`, and no
  workspace. `peeringmanager` and `webex` each keep a copy of the Generic REST code. The repository also has
  comments that describe the earlier model of adapter files and builds.
- Needed: one uv workspace "to solve the duplicate and path issue", "for stuff like peeringmanager using
  genericrestapi" (product owner, 2026-12-05). The workspace is not meant for isolation.
- Not decided yet: the items under "Open questions".

## Sources

- [`spec.md`](./spec.md), sessions of 2026-12-05 (decision 6) and 2026-12-07 (the answers on `genericrestapi`,
  workspace members, the release order and the tag format).
- [`handoff-2026-12-05.md`](./handoff-2026-12-05.md), "Facts about `opsmill/infrahub-sync-adapters` at
  `8d4c6f3`" and "Risks".
- A trial on 2026-12-07 in a scratch clone of `opsmill/infrahub-sync-adapters` at `c1d2b95`. Nothing was pushed.

## Decisions that this work must follow

These come from the sessions of 2026-12-05 and 2026-12-07 of [`spec.md`](./spec.md).

- `opsmill/infrahub-sync-adapters` becomes one uv workspace with one root `pyproject.toml` and one root `uv.lock`.
- `genericrestapi` is a member of the workspace and an adapter that can be installed on its own. `peeringmanager`
  and `webex` depend on it as a member. Their copies of the Generic REST code are removed.
- The out-of-date text of that repository is removed, such as "the adapter file", "the build command" and "a copy
  of `infrahub_sync/adapters/netbox.py`".
- Sync accepts a workspace member in a lock only under three conditions:
    - the root `pyproject.toml` lists it as a member;
    - its path stays inside the fetched repository;
    - it has no build step of its own to run.

  Sync copies those members as files. Every other path, directory, Git or URL source is refused. This rule lives
  in `infrahub_sync/adapter_files/lock.py` of `opsmill/infrahub-sync`.
- Each adapter is tagged on its own, as `<name>/v<version>`, for example `netbox/v1.2.0`.
- Before each Sync release, a workflow of `opsmill/infrahub-sync-adapters` locks the adapters again against the
  libraries of that release (`infrahub_sync/provided_libraries.json`), runs their tests, and tags each adapter
  whose result changed.
- The maintained adapters are not published to PyPI.

## Facts checked on 2026-12-07

- One root `pyproject.toml` with `members = ["adapters/*"]` and `package = false` gave one `uv.lock` for the ten
  projects. `uv lock` resolved 111 packages in under a second.
- `ipfabricsync` takes `urllib3-future` from its own package index through `[tool.uv.sources]` and
  `[[tool.uv.index]]` in its own `pyproject.toml`. In the workspace lock, `urllib3-future` stayed at
  `2.25.909+isolation`, from `https://jawah.github.io/urllib3.future/isolation/simple/`.
- The members appear in the root lock with `editable` sources, for example
  `infrahub-sync-genericrestapi 1.0.0 {editable = "adapters/genericrestapi"}`. Today `lock.py` refuses such
  sources (`lock.py:71`, `:419-436` at `7a12c78`).
- The lock records `pynetbox` twice, split by Python version (`python_full_version >= '3.12'` and `< '3.12'`).
- The trial did not hold the libraries that Sync provides at the versions of `provided_libraries.json`, as
  `invoke adapters.lock` does today for each project. Whether one workspace resolution fits those versions for
  every adapter is not known.

## Dependencies on spec 031

- Spec 031 stores, for each version, the adapter directory, the root `pyproject.toml` and `uv.lock`, and the
  workspace members that the adapter uses. That requires the member rule above in `lock.py`.
- Spec 031 moves the whole Infrahub module to `opsmill/infrahub-sync-adapters`. That project becomes one more
  member of the workspace.
- Until the workspace exists, spec 031 can be tested against the repository with one lock for each project.

## Open questions

- Who owns the root lock, and does every pull request that changes one adapter lock all of them again?
- How the release workflow decides that an adapter's result changed when the lock is shared. The candidates are
  the set of locked files that the adapter resolves to, or its members.
- Whether conflicts between adapters' requirements must be declared to `uv`, and for which adapters.
- Where the tests of each adapter run in the workspace, and with which Python versions.
- Where the end-of-life of the copies of the Generic REST code is announced to users who install `peeringmanager`
  or `webex` from an earlier tag.

## Suggested next step

Run `/speckit-specify` with this brief as input, in a session that has `opsmill/infrahub-sync-adapters` and
`opsmill/infrahub-sync` checked out.
