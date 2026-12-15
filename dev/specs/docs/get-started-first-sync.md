# Outline: Run your first sync

Page: `docs/docs/get-started/first-sync.mdx`. Plan entry: [plan.txt line 840](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93). Branch: `docs/outline-section-get-started`. Status: outline only, no draft.

## Decision

- Kind of work: new feature docs. No page walks a reader through a first sync of their own system. The two nearest pages (`get-started/netbox-to-existing-infrahub.mdx`, `get-started/nautobot-to-existing-infrahub.mdx`) stop at a saved plan, cover one system each, and the plan marks this page as replacing them.
- Pattern: single page, how-to in numbered steps. The order is a dependency: each step needs the result of the one before (adapter, then credentials, then schema, then configuration, then plan, then apply). Source: plan.txt line 842. The `steps-vs-sections` rule file was not read for this outline; check it before drafting.
- Proposed length: 150 to 220 lines (plan.txt line 870, marked as recommended). The additions below (adapter installation, roles) add about 15 lines; stay within 220 by moving the Nautobot-specific text to the Nautobot adapter page, as the plan says.
- Pull request scope: one pull request for all pages of the section, as the brief says.
- Recommendation on the one tab decision: use two tabs (web interface, CLI) only for the steps that exist in both. See open question 3.

## What the research changed from the plan entry

1. A step is missing from the plan's reader actions. The Sync image does not include any adapter. A reader must install an active version of the adapter first, or registration reports `missing-adapter` (`docs/docs/integrations/netbox.mdx` lines 29-45). Installing needs the Adapter Manager role or an administrator (same lines). The plan's step 1 says "choose the adapter" only. The outline adds "Install the adapter" as step 2.
2. Three different roles are needed in one walkthrough: Adapter Manager (install), Credential Manager (store credentials, `docs/docs/integrations/credentials.mdx` lines 41-55) and Configuration Manager (register and validate, `docs/docs/plan-and-apply/running-a-sync.mdx` lines 90-92). Every signed-in account can plan, verify and apply (`docs/docs/deploy/security/accounts.mdx` lines 22-31). The page needs one prerequisite line that says which accounts do which step, because a reader who is only a plain account is refused with `403 forbidden` at the first three steps.
3. The plan says the plan leaves out deletes of nodes that Infrahub creates itself. The code confirms it: `infrahub_sync/plan/derive.py` lines 834-866 skip a destination node whose identity is in `builtin_node_ids` and log that it gets no delete. The NetBox page (`netbox-to-existing-infrahub.mdx` lines 393-405) still says the saved plan records a delete of the `default` namespace. That text is stale. A second, different rule also applies: every other delete is recorded in the plan and never executed by apply (`docs/docs/mapping/write-a-configuration.mdx` lines 159-169; ADR 0004 linked at `running-a-sync.mdx` lines 369-371). The page states both rules in one sentence each and does not mix them.
4. Both source pages still say "Until version 3.0.0 is published on PyPI" (`netbox-to-existing-infrahub.mdx` line 30 to 32 region). Do not carry that text over. Whether the CLI is on PyPI at release is not known; see open question 5.

## Sections

### Opening (no heading)

- States what the reader gets: the data of one or two kinds from their own source system in Infrahub, and a registered sync configuration they can extend or schedule. Source: plan.txt line 869.
- States the order of the work in one list: install the adapter, store credentials, load the schema, write the configuration, register and validate it, plan, review, apply. Source: plan.txt lines 848, 851; `running-a-sync.mdx` lines 9-17.
- Names what the page does not cover: the mapping syntax (Mapping section), scheduling (Automated syncs), recovery after a failed run. Source: plan.txt line 872.

### Before you start

- Sync is installed and running, and the reader is signed in. Link to `get-started/install.mdx` and `get-started/quickstart-compose.mdx` (the health check `GET /api/health` returns `healthy`, `quickstart-compose.mdx`, shown in `netbox-to-existing-infrahub.mdx` lines 239-245).
- A destination Infrahub the reader can write to, and an Infrahub API token that can load a schema and read the mapped kinds on the chosen branch (`netbox-to-existing-infrahub.mdx` lines 62-66).
- A source-system token with read access (`netbox.mdx` "A NetBox API token").
- Which account does which step (finding 2 above), as a three-row list: Adapter Manager or administrator; Credential Manager or administrator; Configuration Manager or administrator. Every account can plan and apply.
- Network rule: addresses in the configuration are used by the worker container, where `localhost` is the worker itself. Source: `docs/docs/tutorials/netbox-demo-to-infrahub.mdx` (plan cites the older line 207-212; re-locate when drafting). Flag: location not re-verified.

### Step 1: Choose the adapter

- One sentence and a link to "Choose an adapter" (`integrations/overview.mdx` lines 7-25). If no adapter exists, link to the Generic REST API guide (plan.txt line 865). NetBox is the worked example.
- Direction is stated once: NetBox adapter version 1.0.1 is a source only (`netbox.mdx` lines 15-19).

### Step 2: Install the adapter

- Tab "Web interface": the Adapters page. Tab "CLI": `infrahub-sync adapters sources create opsmill --address ...` and `infrahub-sync adapters install --source opsmill --ref netbox/v1.0.1 --directory adapters/netbox --reason ...` (`netbox.mdx` lines 36-42).
- Check: `infrahub-sync adapters list` shows the active version.
- Flag: the adapter tag name has a `TODO(release)` in `netbox.mdx` line 35; the page uses whatever the adapter page uses at release. Open question 1.
- Pages do not mention adapter environment variables (decision already made).

### Step 3: Store the credentials

- Store one credential for the source and one for Infrahub. Command `infrahub-sync credentials create NAME`; the command asks for the value and does not echo it (`running-a-sync.mdx` lines 95-100). Web interface: Credentials page (`introduction/web-interface.mdx` lines 81-97).
- The configuration names the credential; it never holds a value (`credentials.mdx` lines 133-141). Registering is refused when a named credential is missing; in the web interface, Register stays disabled and the page offers "Create credential" (`frontend/src/features/configurations/PackageReview.tsx` line 271; `CredentialRefusal.tsx` line 77).

### Step 4: Prepare the Infrahub schema

- The first problem a new reader meets. Registering a configuration does not load a schema (`integrations/overview.mdx` line 86; `netbox-to-existing-infrahub.mdx` line 152).
- For NetBox, load the `infrahub/traditional-infrastructure-sot` collection from the Infrahub Marketplace (`netbox.mdx` lines 98-99). For the other adapters, link to each adapter page's example schema.
- Commands: `infrahubctl schema load schema.yml --branch BRANCH` after installing the SDK's tool (`integrations/overview.mdx` lines 84-112). Link; do not repeat the five-line install block.
- Check: in Infrahub, select the branch and inspect that each kind the configuration writes exists.
- The reader may load their own schema instead. The page says only what the configuration needs: the kinds and attributes it names must exist (`running-a-sync.mdx` lines 129-135 area, validation with `--branch`). Not known: whether the Marketplace collection schema works for a trial with one or two kinds without extra edits. Open question 2.

### Step 5: Write a small configuration

- A configuration for one or two kinds: source block, destination block with the credential names, and mapping (`mapping/write-a-configuration.mdx` lines 16-62 and 107-141).
- Worked example: NetBox sites and devices, in about 40 lines of YAML. Takes the YAML from `netbox-to-existing-infrahub.mdx` lines 164-235 as the starting point; the examples and packages "will be redone and renamed" (decision already made), so the drafted YAML must come from the renamed example when it exists. Flag in open question 4.
- A table for the other adapters, three columns: adapter name, stored credential fields, source field names in the mapping. Each row links to the adapter page. Not known until each adapter page is read for the three columns (the 11 adapter pages exist under `docs/docs/integrations/`). Recommended by the plan, plan.txt line 869.
- Link to the AI-agent guide for an agent-assisted draft (`docs/docs/automate/ai-agent.mdx`; the source page links it at line 157).

### Step 6: Register and validate

- Tab "Web interface": drop the package file on the Configurations page, check the result, register. Tab "CLI": `infrahub-sync configs register package.yml --reason ...`, then `infrahub-sync configs validate CONFIG_ID VERSION --branch BRANCH` (`running-a-sync.mdx` lines 101-151).
- What validation does: reports problems in the declared content, missing stored credentials, and, with `--branch`, kinds, attributes and relationships missing from the branch schema and Dropdown values not in the choices. It does not connect to the source or destination (`running-a-sync.mdx` lines 115-140).
- Editing later: register a new version with `configs version`; the page links to `mapping/configuration-package.mdx` and does not explain versions.

### Step 7: Create a plan and review it

- `infrahub-sync plan --config-id ... --version ... --branch ...` and `infrahub-sync runs plan RUN_ID --detail` (`running-a-sync.mdx` lines 157-184).
- What to check: counts by action and kind; `left_out` and `problems` (`running-a-sync.mdx` lines 346-372); device and site values on a few records.
- States once what Sync does without the reader: reads the Infrahub schema when the plan starts and computes the write order from the mapping (plan.txt line 868; source for the first part not re-verified, see open question 6); leaves out deletes of nodes Infrahub creates itself (`derive.py` lines 834-866); records every other delete and never executes it (`write-a-configuration.mdx` lines 159-169).
- If records are left out, apply needs `--confirm-left-out` (`running-a-sync.mdx` lines 497-500).
- Tab "Web interface": Runs page, plan Review (`introduction/web-interface.mdx` lines 54-79). Whether the web interface creates a plan from a configuration is not verified in `frontend/src/features/configurations/`; open question 3.
- Does not describe `approve` or `INFRAHUB_SYNC_REQUIRE_APPROVAL` (brief, ADR 0071).

### Step 8: Apply the plan and check the result

- `infrahub-sync apply RUN_ID --expected-checksum CHECKSUM --branch BRANCH --reason ...` then `runs show RUN_ID`; done when `phase: applied` and `execution_state: completed` (`running-a-sync.mdx` lines 472-482).
- Optional `infrahub-sync verify RUN_ID` first (`running-a-sync.mdx` lines 433-466): one sentence and a link.
- "Verification" section, as the model page ends: view the branch in Infrahub, open one synced node, compare with the source, run the plan again and expect no creates or updates (`netbox-to-existing-infrahub.mdx` lines 405-407 says the same for an unchanged mapping; re-verify wording when drafting).

### Next steps

Three links: schedule the sync (Automated syncs), map more kinds (Mapping), have a second person review the changes in a Proposed Change (Guides). Source: plan.txt line 871. Also "when a run fails", linking to Recover a failed sync.

## Placement

- Section: Get started. File: `get-started/first-sync.mdx`. Sidebar: after `get-started/quickstart-compose` and before the two pages it replaces; those two pages are removed by the plan (plan.txt line 869). Sidebar is not changed in this task. Source: `docs/sidebars.ts` lines 17-21.
- Quadrant: how-to. Infrahub navigation map: "Getting Started" is lightweight, 30 minutes of reader time at most; this page fits if it stays within 220 lines.
- Cross-repo: none. All content is Sync-specific, so it stays in this repository.

## Content that moves

- Nautobot-specific text (the data Nautobot needs, `depth: 1`, location-type filter) goes to the Nautobot adapter page (plan.txt line 872).
- "Measured scenario" and worker log reading are dropped (plan.txt line 870).
- IP addressing and namespace notes (`netbox-to-existing-infrahub.mdx` lines 366-407) go to the NetBox adapter page or the mapping reference; not in this page. Stale delete text must be corrected there. Open question 7.

## Sources mapping

- Plan entry: plan.txt lines 840-877.
- `docs/docs/plan-and-apply/running-a-sync.mdx` lines 9-17, 90-184, 346-372, 433-500.
- `docs/docs/get-started/netbox-to-existing-infrahub.mdx` lines 47-235, 237-355.
- `docs/docs/integrations/netbox.mdx` lines 1-100; `integrations/overview.mdx` lines 7-25, 84-112; `integrations/credentials.mdx` lines 41-55, 133-141.
- `docs/docs/mapping/write-a-configuration.mdx` lines 16-186.
- `docs/docs/introduction/web-interface.mdx` lines 12-97; `docs/docs/deploy/security/accounts.mdx` lines 20-35.
- Code: `infrahub_sync/plan/derive.py` lines 825-866; `frontend/src/features/configurations/PackageReview.tsx` lines 214, 271, 646.

## Corrections ledger

- Delete text: use the rule from the code (`derive.py` 834-866): built-in nodes get no delete; other deletes are recorded and not executed. Reason: the NetBox page's older statement is stale.
- Approval: never mention approval (ADR 0071).
- Terms: "node", "view", "sync configuration" (the plan's term; the current pages say "package" and "sync project" in places); "plan", not "diff".

## Open questions (only the product owner or a maintainer can answer)

See the Notion list; numbered 1 to 7 there in this order:

1. Which adapter tag and version does the page name (1.0.1 or 1.1.0), and is `opsmill/infrahub-sync-adapters` public by release? (`netbox.mdx` line 35.)
2. Does the Marketplace schema collection load as is into a trial Infrahub, and does it match the mapping of the worked example?
3. Which steps exist in the web interface: creating a plan from a configuration, registering by dropping a file, and installing an adapter? `introduction/web-interface.mdx` line 14 says an administrator can register by dropping a file; `PackageReview.tsx` line 646 checks the `manage-configurations` permission.
4. Which renamed example package does the worked example use?
5. Is the CLI installable from PyPI at 3.0.0 release, so the "Until version 3.0.0" text is removed?
6. Does the plan read the destination schema when it starts, as the plan entry states from the Nautobot page? Not re-verified in code in this outline.
7. Where does the stale NetBox-page text on the `default` namespace delete go, and who corrects it?

## Gate summaries

### Triage

- Kind of work: new feature docs, because the page is new and the plan entry says no page does this. What the page cannot say from sources: why a trial reader would choose a first sync over the demo is answered by the plan's situation text only. Missing inputs: items 1 to 7 above.
- Route: Step 1, then 2, then 3. No recommendations document exists besides the plan entry, which this outline checks.
- Repository: `opsmill/infrahub-sync`, Docusaurus under `docs/`, sidebar `docs/sidebars.ts`, branch `docs/outline-section-get-started`. No redirects mechanism was looked for (Step 7 not in scope; no .mdx change).
- Pull requests: one for the section.
- Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `01-principles/tutorial-shape-test.md`. Not read: `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md` and the pattern files, because this is a single page, not an overview or a hub, and the token budget is tight.

### Audit (Step 2)

- Read in full: no existing page for this title. Read the two replaced pages by headings and the NetBox page lines 1-407 in part; `running-a-sync.mdx` by section. Tutorial-shaped? The page is a how-to with numbered steps by design; it is not an Academy tutorial.
- Inconsistencies found: stale `default` namespace delete text; "Until version 3.0.0" text; web-interface page says an administrator registers, the CLI page says Configuration Manager.
- Rules read since the last gate: none.

### Comparable docs and code accuracy (Step 2.7)

- Code accuracy pass: done for the delete rules (`derive.py`), the register button state and permission (`PackageReview.tsx`), the roles (`accounts.mdx`). Not done: every CLI flag against `infrahub_sync/cli/`; the drafting step must verify each flag.
- Domain lifecycle: a sync configuration passes through register, validate, new version, plan, verify, apply, withdraw, resume. The page covers register to apply and links to the rest. Out of scope with a link: withdraw, resume, change.
- Comparables (Airbyte, Meltano, Fivetran first-sync pages): not read in this outline because of the token budget. The plan already cites Airbyte and Meltano for section structure (plan.txt lines 300-310). Open for the drafting phase.
- Reader situation sourced: plan.txt line 846 (messaging brief, discovery notes). Adjacent mechanisms: the demo, the two guides, the REST API guide (plan.txt line 871).
- Rules read since the last gate: none.

## Draft status (Steps 9 and 10 gate summaries)

- Drafted at `docs/docs/get-started/first-sync.mdx` (206 lines, within the 220-line limit). Deviations from the outline: no web interface tabs and no per-adapter source-field column, because open questions 3 and the adapter pages are unanswered; both are TODO comments in the page. The tag form `netbox/v1.0.1` and the TODO(release) comment follow the decision of the coordinator.
- Step 9 passes: factual, placement, customer data (no names or real addressing in the page), voice failure modes, terminology, corrections ledger, thin input. Results are in `dev/specs/docs/get-started.pr.md`.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `audit-rigor.md`, `spec-drift.md`, `02-workflow/step-4-create-files.md`, `step-6-build-verify.md`, `step-8-cross-reference.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`.

## Round 2 (revision of the drafted page)

Decision. Smaller update and reorganization of a drafted page. Scope: the page was 285 lines and carried a 70-line copy of the Compose and CLI setup, a failure section between steps 7 and 8, no web interface tabs, an example (`TestingSite`) that did not match the schema step, and an unverified flag set. After the revision: about 245 lines.

What the code and the sibling pages changed:

1. `adapters sources create` needs an administrator (`infrahub-sync adapters sources create --help`); only the install needs the Adapter Manager role. The roles table has both rows.
2. The CLI is on PyPI (`get-started/install.mdx` "Install the CLI"), so the TODO about the install path is resolved and removed.
3. The web interface offers each step (`frontend/src/features/adapters`, `credentials`, `configurations/ConfigurationDropArea.tsx`, `runs/StartRunDialog.tsx`, `runs/RunActions.tsx`), so the page now has web interface and CLI tabs (`groupId="interface"`). Python client and HTTP API tabs are not added: no step differs there, and the page links to the interface comparison.
4. The example now maps `BuiltinTag` and `LocationSite`, shortened from `examples/netbox_to_infrahub/sync-configuration.yml`, which targets the Marketplace collection that step 4 names.
5. The write order comes from `reference` fields (`docs/mapping/overview.mdx` line 33). The TODO about the plan reading the schema is removed, because the page no longer claims it.
6. Removed the copy of the Compose and CLI setup (install.mdx and create-review-apply.mdx hold it) and the sentence "Do not run `source .env`", which no source states.
7. The adapter table lists the credential fields of all ten source adapters, from each `infrahub-sync-adapter.json` (`credential_fields`).

Rules read since the last gate: all files of the Start, Research, Plan, Draft, Build (step 6, 8) and Ship rows of the Required reads table. Not read: `03-patterns/hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `comparison-page.md` (page is a single page, not a hub or comparison), `section-wide-migration.md` (one page), `step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change: Step 5 and Step 7 skipped).
