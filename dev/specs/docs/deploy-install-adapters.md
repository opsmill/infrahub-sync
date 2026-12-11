# Outline: Install and manage adapters (`docs/docs/deploy/install/adapters.mdx`)

Branch `docs/page-deploy-install-adapters`, from `origin/docs/v3-sidebar-sections` (PR #476). The user is not available, so each gate below is written here and the work continues. Source mapping links are internal; this file stays uncommitted by the skill's rule, but the coordinator asked for a commit after the outline, so the mapping names code paths and no customer or person.

## Gate 0: kind of work

- Kind of work: reorganizing existing docs, inside one page. The page exists (848 lines) and the facts come from the code; the plan has no entry for it (the pages it replaces, `adapters/git-runtime.mdx` and `adapters/managing-adapters.mdx`, were written after the plan's snapshot, and `docusaurus.config.ts` redirects both to this page). Placement comes from the structure decision "Deployment & management" > "Install & configure".
- Missing input: nothing that blocks. The page covers mechanics and operations. The situation that makes a reader install adapters is already on `integrations/overview.mdx` (Install the adapter); this page links to it instead of repeating it.
- Route: Step 1, 2, 2.7, 3. No outline from the user, so no Step 2.5.
- Pull requests: one branch, local only; the coordinator merges.

Rules read since the skill started: `SKILL.md`, `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

## Gate 2: audit of the existing page

Origin: `git remote get-url origin` is `opsmill/infrahub-sync`, not Infrahub main. Detected: docs in `docs/docs/`, Docusaurus (`docs/sidebars.ts`, which the coordinator owns), no redirects-pending directory (redirects are in `docs/docusaurus.config.ts`, which the coordinator owns, so Steps 5 and 7 are skipped for this page), base branch `docs/v3-sidebar-sections`, build `cd docs && pnpm run build`, lint `uv run rumdl check`, Vale if installed.

What is wrong, by section (line numbers are of the page at commit `fa4d86ae5`):

| Lines | Section | Finding |
|---|---|---|
| 5-23 | Opening | Opens on mechanism (where the files are stored), not on what the reader does. "See Git adapter runtime" names the old page. "Sync" alone is the actor of many sentences. |
| 25-42 | Who can do what | Correct; keep. |
| 44-75 | Adapters page of the web interface | Labels checked against `frontend/src/features/adapters`: all match. The page says the default action is "Check"; the form's primary button is **Check** and the secondary is **Install without a check**. The web interface is described apart from the CLI, so the install is explained twice. |
| 77-97 | Versions of a new deployment | Correct, but the list of maintained adapters is empty (`maintained_adapters.json`), so most of the section describes a mechanism that does nothing in this release. |
| 99-134 | List, show, history | Wrong in three places: `adapters show` prints no address; `adapters history` rows print no address, checksum or lock; `adapters list` also prints the number of kept versions. |
| 136-150 | What an adapter can access | Correct (`__init__.py:250-254`); keep, and add the destination adapter. |
| 152-208 | Install an adapter version | CLI only. States that the command prints the lock SHA-256 and the commit SHA; `_echo_action` prints neither. Omits `422`/`502` statuses and that installing the active version again writes nothing. |
| 210-238 | What an install refuses | The row `adapter-declaration-invalid` is wrong: an unreadable declaration or an unsupported format version is refused as `adapter-source-invalid` (`source_archive.py:_source_declaration`); `adapter-declaration-invalid` is only for a version that cannot be recorded. |
| 240-256 | Reserved names | The example `sources create opsmill` lacks `--public`. |
| 258-293 | Stored sources and removal | Correct. |
| 295-331 | Record an adapter source | Says that after a change of the encryption key an install fails with `adapter-git-unavailable`; the code answers `500 adapter-access-undecryptable` (`adapter_actions.py:763-779`). Also this section comes after the install that depends on it. |
| 333-375 | Package indexes, network | Correct. Duplicated by the Compose sections at 791-840. |
| 377-428 | Installed versions on the workers | Correct. Last sentence (142 MiB, 17,500 files) has no source at the branch head: the figure comes from an old Compose comment. Removed. |
| 430-506 | When a run cannot load its adapter | Says a run loads only the adapter of its source; a plan and a sync also load a destination adapter other than Infrahub (`loading.py:49-64`). |
| 508-519 | Upgrade an alpha deployment | Belongs to the upgrade page; kept as a short pointer because the adapter step is not on that page. |
| 521-663 | How an adapter reaches a sync | Line 523 starts mid-sentence ("reads and stores during an install, ..."). "Checks before each run" and "Readiness and removal" repeat the worker section. The "Shared REST code" section names only `genericrestapi`; the adapters repository at `origin/main` also holds `djangorestapi`, which Peering Manager depends on. "Earlier models" describes a design no release shipped. |
| 665-706 | Install an adapter of your own; Load an adapter from a file path | Not for an operator. The first repeats `automate/build-an-adapter.mdx`; the second describes the plugin loader of a development script. Both removed from this page. |
| 708-840 | Three Compose sections | Repeat the worker, settings and network sections above with the Compose names. Line 793 reads "an Adapter Manager or an Adapter Manager or an administrator". Merged as subsections of the general sections, with the anchors kept. |
| 842-848 | Related pages | Link text names old pages ("Git adapter runtime", "Local adapters"). |

Inbound anchors that other pages use and this page keeps: `install-an-adapter-version`, `record-an-adapter-source`, `set-the-package-indexes`, `when-a-run-cannot-load-its-adapter`, `how-an-adapter-reaches-a-sync`, `adapter-runtime-access`, `adapter-unpack-directory`, `installed-versions-on-the-sync-workers`, `settings-of-the-deployment-for-adapter-files`, `adapter-install-network`, and the required `schedules-whose-runs-are-refused-for-their-adapter`. Also read by `tests/compose/test_documentation.py`: the page must stay in the list of Compose pages and every `infrahub-sync` call in a code block must name commands the CLI has.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

## Gate 2.7: comparable docs, code accuracy, gaps

Comparables (feature class: plugin or extension management in an operated service), read in this session: Grafana "Plugin management" (`grafana.com/docs/grafana/latest/administration/plugin-management/`), Meltano "Plugin management" (`docs.meltano.com/guide/plugin-management`) and HashiCorp Vault "Plugin management" (`developer.hashicorp.com/vault/docs/plugins/plugin-management`). What the pages I read have, and this page lacked or buried: Grafana opens with the roles that may install, update and uninstall, and gives one procedure per way to install; Meltano explains pinning a version so that a later release does not break a working pipeline, and a remove command; Vault registers an external plugin with a checksum. I did not read Airbyte's or others' pages.

- Added from them: who may do what first (already a table, moved to the top); the install procedure in four interface tabs; "go back to an earlier version" as a section (install the earlier tag again; there is no activate command); what happens to saved plans, schedules and runs when the version changes (sourced from `adapter_actions.py`, `loading.py`, `schedules.py`). The advice to name a tag or a commit and never a branch is already on the page and comes from `git_source.py:27-28`.
- Adjacent Infrahub mechanism a reader may confuse this with: the Infrahub adapter (part of Infrahub Sync, never installed) and an adapter of one's own (Build an adapter). Stated in the opening and in "Reserved adapter names".
- Lifecycle walk (domain-lifecycles has no row for Sync; built from `cli_adapters.py`, `adapter_routes.py`, `adapter_access_routes.py`): record a source, change its token, delete it; install, check, reinstall, go back; list, show, history; remove a version; remove by expiry at the next install; run loads; failure and repair; worker install and readiness. Each has a section. Not covered because the code has none: activate an earlier version; edit a source address; rename a source.
- Code accuracy pass, facts changed against the old page: listed in the audit table above and in `deploy-install-adapters.checks.md`.
- Product facts that the code cannot give (open questions, in `deploy-install-adapters.questions.md`): whether `opsmill/infrahub-sync-adapters` is public at release, and the first tag; whether an install validates configurations whose destination block names the adapter (the store reads source blocks only); the installed size of the largest adapter.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

## Gate 3: outline

Scope. Asked for: fix the example (`--public`) and the "Shared REST code" section. Fuller rework: also fix the five wrong facts above, add interface tabs to the install, remove the sections that belong on other pages, merge the Compose sections, and repair the broken sentence. Recommendation: the fuller rework, because the page has a sentence cut in half and a duplicated role name, and the wrong error code for a changed encryption key would send an operator to the wrong repair. Left out of this page and listed in the report: the Helm side (on `configure.mdx`), the link text on other pages.

Placement: Deployment & management > Install & configure, how-to with reference sections (per the navigation map, "Install & configure" is operator work; adapters are operated, not modeled). Pattern: single page, kept. Not split, because other pages link to nine anchors on it and the coordinator owns the sidebar. Satellite split: none.

Title: unchanged (task form, "Install and manage adapters"). Front matter `description`: one sentence.

Sections, in this order (the order of the reader's work: record, install, view, remove, then operate and repair). Each line is what the section states, with its source.

1. Opening. Definition: an adapter connects Infrahub Sync to one kind of system; Infrahub Sync includes the Infrahub adapter and every other adapter is installed from a Git repository (`adapter_files/declaration.py:44-51`). The installed version is active for every configuration; a configuration names an adapter and no version; a sync records adapter name, version, commit SHA, lock SHA-256 (`cli.py:1470-1476`). Links: Choose an adapter, Build an adapter.
2. Who can do what. Table kept (`route_permissions.py`, `adapter_access_actions.py:6`, `cli_adapters.py:48-53`).
3. Adapters in a new deployment. Only Infrahub; the list of maintained adapters is empty, so a start installs nothing (`maintained_adapters.json`); when a release lists adapters, what a start does (`adapter_bootstrap.py`, 300 seconds `pending_installs.py:33`).
4. Record an adapter source `{#record-an-adapter-source}`. Administrator only; address rules; name from address; `--public` and `--token-stdin`; delete; encryption key failure (`adapter_actions.py:763-779`); both OpsMill repository example here with `--public` and a release TODO.
5. Install an adapter version `{#install-an-adapter-version}`. Tabs: web interface, CLI, Python client, HTTP API (`SourceForms.tsx`, `cli_adapters.py:540-597`, `client.py:1265-1312`, `adapter_routes.py:133-157`). What the request does, in numbered order, because the order is a dependency. Time limit 600 seconds, CLI waits 660 (`adapter_source_install.py:54`, `client.py:144`). Outcomes: `201`, `200`, `422`, `502`. Subsections: check first; go back to an earlier version; what an install refuses `{#files-that-sync-refuses-at-registration}` (table, corrected); reserved adapter names `{#reserved-adapter-names}`; what happens to configurations, plans and schedules after an install.
6. View adapters and their history. `list`, `show`, `history`, `runs show` with the columns the CLI prints (`cli_adapters.py:234-448`).
7. Remove an adapter version. Administrator; active version refused; expiry of old sources at the next install; saved plans (`adapter_routes.py:181-202`, `adapter_installs.py`).
8. Installed versions on the sync workers `{#installed-versions-on-the-sync-workers}`. One place for what a worker does: install, paths, lock files, comparison with the manifest, readiness every 60 seconds, removal, compiled code and `noexec`. Subsection on Docker Compose `{#adapter-unpack-directory}`.
9. Settings of the deployment `{#settings-of-the-deployment-for-adapter-files}`. Table kept (`settings.py:79-116`, `validate_settings`). Subsection `{#adapter-file-settings}`: change a limit on Docker Compose.
10. Package indexes and the network of an install: `{#set-the-package-indexes}`, `{#network-of-a-build}`; Compose subsection `{#adapter-install-network}`; `ipfabricsync` index.
11. When a run cannot load its adapter `{#when-a-run-cannot-load-its-adapter}`; subsection `{#schedules-whose-runs-are-refused-for-their-adapter}`.
12. What an adapter can access during a run `{#adapter-runtime-access}`.
13. How an adapter reaches a sync `{#how-an-adapter-reaches-a-sync}`: diagram, steps, what each place keeps, what changes the version a run uses, shared REST code (`git_source.py:35-44`; adapters repository `origin/main`: `webex` and `peeringmanager` locks).
14. After an upgrade from an alpha `{#upgrade-an-alpha-deployment}`: short.
15. Related pages, each with a clause that says what is there.

The why-layer (claim the page makes without a source): none beyond the opening of section 5 ("install again the earlier tag to go back"), which comes from the code: there is no activate command (`adapter_installs.py` docstring, FR-051). No reasoned claim is added.

What the research changed: the install is one procedure for four interfaces, so it takes tabs (the Deploy and Mapping sections already do this with `groupId="interface"`); the web interface section is folded into them. Removed three sections that were not operator work. The Compose duplicates become subsections so the anchors other pages use stay.

Pull request scope: one pull request for the page; the coordinator merges.

Cross-repo placement: none.

Sources: the code paths named above; `dev/specs/031-registered-adapters/adapters-page-decision.md` for the name rule; `/Users/bkohler/automation/opsmill/infrahub-sync-adapters` at `origin/main` for the adapters repository.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`
