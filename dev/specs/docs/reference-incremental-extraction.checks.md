# Checks: Incremental extraction

## Subject walk (36 sentences, tables none)

| # | Subject | Verb | Result |
|---|---|---|---|
| 1 | Each `plan` and `sync` stage | reads | fine |
| 2 | No setting, command option or API field | makes (a run read) | fine: states what none of them can do |
| 3 | The `incremental` setting | is accepted and not used | fine |
| 4 | Each stage | starts / removes | fine: the stage's code creates and removes the directory (`service/scratch.py`) |
| 5 | The stage | has (no copy) | fine |
| 6 | The `verify` and `apply` stages | use / do not run | fine |
| 7 | (imperative) view it | prints (`runs show`) | fine |
| 8 | See (imperative) | | fine |
| 9 | `incremental` | accepts | fine: a field accepts a value |
| 10 | No code | reads | fine |
| 11 | A sync configuration | is registered and runs | fine |
| 12 | Validation | reports | fine |
| 13 | A warning | does not prevent | fine, property of a severity (`validation-messages.mdx:15`) |
| 14 | The declarations | set | fine |
| 15 | The other adapters | set | fine |
| 16 | Validation | reports (twice) | fine |
| 17 | `configs convert` | keeps / leaves out / lists | fine |
| 18 | The 2.x options | do not exist | fine |
| 19 | The release notes | describe | fine |
| 20 | A plan | records | fine |
| 21 | `apply` | does not execute | fine |
| 22 | `plan` and `runs plan` | print | fine |
| 23 | A plan | derives | fine |
| 24 | A read of only the changed records | gives | fine |
| 25 | A comparison against it | can produce / miss | fine |
| 26 | Every 3.0 read | is | fine |
| 27 | `plan` and `runs plan` | print | fine |
| 28 | The engine | has / uses (no 3.0 stage uses it) | fine |
| 29 | Direct execution | keeps | fine |
| 30 | A cursor, a side snapshot, the schema sub-hash | is (definitions) | fine |
| 31 | An earlier run with a different schema sub-hash | disables | fine |
| 32 | `execute_run` | takes | fine |
| 33 | The engine | reads / needs / reads | fine |
| 34 | No product code | writes | fine |
| 35 | Every kind | reads in full | fine |
| 36 | The product store / the service / no code | records / records / compares | fine |

Rewritten after the first draft: 6 (a plan and a sync "read" became the stages; the side "shows" became `runs show` prints; a source "gets" a warning became validation reports; a plan "read" both sides became both sides "were read"; a read "reports" deletes became a comparison "can produce"; a different digest "disables" became an earlier run with a different schema sub-hash).

## Verb walk (non-technical verbs and expressions: 14)

| Verb or expression | Sentence | Decision |
|---|---|---|
| reaches | "no 3.0 stage reaches it" | replaced by "uses" |
| falls back | "falls back to a full read" | replaced by "reads in full" |
| gets (the warning) | warning sentence | replaced by "validation reports" |
| work from (the saved plan) | verify and apply | replaced by "use" |
| keeps (the key / the layout) | convert; direct execution | literal: retains; kept |
| leaves out | convert | literal; kept |
| starts in a directory | stage | literal; kept |
| removes | stage | literal; kept |
| prints | commands | literal; kept |
| derives | plan | technical term used in the code (`derive_deletes`); kept |
| comes to | none | not used |
| carries | none | not used |
| lists among | convert | literal; kept |
| compares against | deletes | literal; kept |

Replaced: 4 of 14.

## Naturalness read

Read the page continuously. The five sections open differently (a statement of what runs, a stage behavior, a setting, a command, a rule about deletes). No sentence repeats a second-person pattern. No sentence found that says nothing.

## Facts checked against the code

| Claim | Source |
|---|---|
| Every plan and sync stage reads in full; nothing sets otherwise | `execution.py:1223` default `full_extract=True`; `execution.py:1341` sets `force_full_extract`; no `full_extract=False` call (grep over `infrahub_sync`); `potenda/__init__.py:739-753` forced full ignores the cache |
| No command option or API field | no `full.extract` match in `cli*.py`; none in `client` or `service` routes (grep) |
| Stage scratch directory is empty, private, removed | `service/scratch.py:1-60` |
| `verify` and `apply` do not extract | `execution.py:1290-1304`; `dev/knowledge/incremental-and-cache.md:119` |
| `runs show` prints mode `full` | `create-review-apply.mdx:76-92`; `potenda/__init__.py:922` |
| `full_resync_every` default 10, read by no code | `infrahub_sync/__init__.py:182`; grep finds no other use |
| Warning `optional-feature-unqualified`, severity warning | `configuration/warnings.py:136-160`; `validation-messages.mdx:15,94` |
| Declarations: Infrahub true; NetBox, Nautobot true; other nine false | `infrahub_sync/adapters/infrahub.adapter.json:29`; `infrahub-sync-adapters` `origin/main` `adapters/*/infrahub-sync-adapter.json` |
| `configs convert` keeps or drops `incremental` with the reason | `configuration/conversion.py:476-483`; `cli.py:1305-1360` |
| 2.x options `--full-extract`, `--no-full-extract` | `release-notes/infrahub-sync/release-2_0_0.mdx:63-64`; absent from `cli.py` |
| Deletes only when both sides full; `delete_operations_computed` | `potenda/__init__.py:1159-1167`; `plan/derive.py:929`; `plan/writer.py:323` |
| Notice printed only when false; deletes not executed | `cli.py:1720-1727`; callers `_echo_plan` from `plan_cmd` (2318) and `runs_plan` (2948) |
| Built-in destination nodes get no delete | `plan/derive.py` (builtin skip), `plan/write_surface.py:170-182` |
| Incremental branch conditions, per-kind fallback | `cache/incremental.py:57-110`; `potenda/__init__.py:779-794` |
| `cursors.json` never written | `persist_cursors_for_run` at `potenda/__init__.py:1663` has no caller |
| No adapter supplies a safe cursor | `safe_cursor_before_load` is defined only in `cache/cursors.py`; no match in `infrahub_sync/adapters` or in the adapters repository |
| `runs_since_full_extract` stays 0 | `service/flow.py:530-546` (`full_extract=True`); `product_store/store.py:3367` |

## Step 9 passes

- Factual: every claim above re-opened after the final edit.
- Placement: the page path and the sidebar entry are unchanged (`docs/sidebars.ts:170`); inbound links `how-it-works.mdx:39` and `release-2_0_0.mdx:66` still resolve.
- Customer data: no names, addresses or quotes; grep for `@` and IP literals found none.
- Terminology: "sync configuration", `plan`, `sync`, `verify`, `apply`; no "package".
- Corrections ledger: no user corrections in this pass.
- Overview content and thin input: not an introducing page; the page states what a reader gets before any internal detail.
- Marker words (`simple`, `simply`, `easy`, `easily`, `just`): none.
