# Outline: Move from V2 to V3 (`docs/docs/deploy/maintain/v2-to-v3.mdx`)

Plan entry: plan.txt line 3169. Page type: how-to. Kind of work: rewrite (434 lines before). Target length: 120 to 180 lines; the new page is a little longer because it keeps one report example and two sections that other pages link to.
Gate summaries (the user is not available):

- Step 0 triage: rewrite in place. The V2 file is `config.yml`, the 3.0 file `sync-configuration.yml`. The page uses "sync configuration" and "configuration", never "package".
- Step 2 audit: the old page is accurate on `configs convert` (options `--output`, `--force`, `--yes`, `--live-schema`, `--source-url`, `--destination-url` in `infrahub_sync/cli.py` line 1306) but carries a contributor row, a release-check description, a table of every V2 key and the long address and credential rules. It also names a ticket (INFP-654) and says "in this release".
- Step 2.5 and 2.7: the plan entry is the approved structure. The statement that Infrahub is the only destination is not written (the plan says so; #479 lets Peering Manager be a destination). No Notion access, so the web interface warning and the migration milestone are open points.

## Reader and situation

- Reader: a person whose team runs V2 sync projects (a `config.yml` for each, run from the command line or a scheduler) and must move them to 3.0.
- Reader question: I use V2. What changes, and how do I convert my sync projects?

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Opening | There is no in-place migration; the reader starts a new installation, converts and registers each configuration, and reads a new plan. Nothing that V2 stored carries over. | old page lines 5-16, 37-55 |
| 2 | What changes | Table of six areas: installation, configuration and credentials, code generation, registration, plan and apply, adapters. | old page lines 20-29 |
| 3 | Check what can move | `store` block is refused and is deleted; an adapter that is a file path, a dotted path or an entry point is refused (adapter project instead); the adapter must be installed. | conversion.py lines 305-316; adapters.mdx lines 665-706 |
| 4 | Move a V2 configuration to V3 (anchor kept) | Steps: sign in to the Sync API, run `configs convert`, read the report, confirm, create the stored credentials, register. `--live-schema` for prefixes and IP addresses. Addresses that V2 read from the environment. | old page lines 66-286; cli.py |
| 5 | Configurations that the command refuses (anchor kept) | Short list; nothing is written; each reason is printed. | old page lines 337-378 |
| 6 | Read the first plan against the data that V2 wrote | A plan reads Infrahub as it is; updates replace each relationship set; deletions are listed and never applied. | old page lines 57-64 |
| 7 | Run syncs from a scheduler | `sync` asks to confirm the destination and the branch, and needs `--yes` without a terminal; `approve` is gone. | cli.py lines 2335-2360 |
| 8 | Where each V2 task is documented now | Table. | old page lines 399-413 |
| 9 | Wrapper equivalents (anchor kept) | Table kept for the two pages that link to it. | old page lines 415-434 |

Removed: the table of every V2 key (the reference pages), the description of a release check, the Contributor row, the ticket ID, "in this release".

## Open points

- Whether users convert projects themselves or Infrahub Sync converts them automatically (not decided).
- The web interface warns about the move; the documentation does not say so yet.
- Whether V2 projects that write to Peering Manager convert (depends on the installed adapter version declaring the role `destination`).
- The release that this page first ships with (3.0 or 3.1).
- The wrapper section is about an earlier alpha; `ai-agent.mdx` and `install.mdx` link to it. It can go when those links go.
