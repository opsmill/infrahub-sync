# Outline: Upgrade Infrahub Sync

- Page: `docs/docs/deploy/maintain/upgrade.mdx` (new file, merged from existing pages). Plan entry: [plan.txt lines 3105-3159](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
- Kind of work: reorganizing existing docs (a merge). Sources: `docs/docs/deploy/observe/day-2-operations.mdx`, `docs/docs/deploy/install/compose-deployment.mdx`, `docs/docs/deploy/install/kubernetes.mdx`.
- Page type: how-to with a tab for Docker Compose and a tab for Kubernetes. Proposed length: 80 to 130 lines while only the reset exists, with a warning at the top about the deleted history.
- Branch: `docs/outline-section-deploy-a`. One pull request for the section (to confirm).

## Decision

- Scope options:
  - Asked for: the page from the plan, which states what an upgrade deletes today.
  - Fuller: also remove the same procedure from `day-2-operations.mdx` lines 71-133 and the reset text in `compose-deployment.mdx` lines 1587-1665 and `kubernetes.mdx` lines 717-730, so that one page owns it.
- Recommendation: the fuller scope in Step 8. Reason: three pages describe the same reset today, and "Resetting this alpha to a fresh deployment" is linked from four places (`day-2-operations.mdx` line 127, `kubernetes.mdx` line 730, `troubleshoot.mdx` line 41, `compose-deployment.mdx`).
- Open: whether the page is written for 3.0.0 final only, or for the alpha as well (question 1).

## What the research changed

- The domain lifecycle for an upgrade, built from the code and pages rather than from memory: choose a release, stop new work, wait for unfinished runs, upgrade the CLI and the services, check health, replace with a fresh installation, go back to an earlier release, back up and restore. Going back and backup have no verified procedure (`deploy/install/platforms-and-limits.mdx` lines 52-53). The page says so, since the reader's next question after an upgrade is how to go back.
- The refusal to start on an older product database is real in code: `infrahub_sync/product_store/store.py` lines 536-546 list the approval columns of `product_runs`. It exists because of plan approval's removal (ADR 0071) and applies to databases created by an alpha. Whether it matters for 3.0.0 final readers is not known (question 2).
- Kubernetes upgrade facts the plan omits and the sources hold: the bootstrap Job is named after a hash of its inputs and runs again when one changes (`kubernetes.mdx` lines 672-682); the new Sync API pod refuses to start until the Job writes its bootstrap record (lines 686-688); do not send requests before `helm upgrade` returns when a setting changed without a version change (lines 693-698). The outline includes these as one short list because they decide what the reader does after the command.
- Not carried over: the timing numbers from one test cluster (`kubernetes.mdx` lines 683-691). They describe one upgrade, and the plan does not list them.

## Section plan

Paths relative to `docs/docs/`.

### Warning at the top (2 to 3 lines)

- Infrahub Sync has no in-place migration of stored records. A release that needs a new state needs a fresh installation, which deletes every registered sync configuration, run, saved plan and file. The release notes say which release needs one. Source: `deploy/observe/day-2-operations.mdx` lines 75-78; `deploy/install/compose-deployment.mdx` lines 1597-1601 and 1616-1627; `deploy/install/kubernetes.mdx` lines 722-730.
- No upgrade or return to an earlier release is verified. Source: `day-2-operations.mdx` lines 119-120; `platforms-and-limits.mdx` lines 52-53.

### What a team keeps and loses today

- Situation: a team that runs Infrahub Sync for months needs the history of each sync, including who started it and what it changed; today the only documented move to a new release resets that history. Source: plan line 3111 (capabilities page "Run Infrahub Sync as a production service", messaging brief "3. Jobs", roadmap INFP-663). Reasoned from sources the plan cites; the pages themselves were not read for this outline.
- Planned, not available: an upgrade from one 3.x release to the next that keeps past syncs and saved plans (INFP-663). The page marks it as planned and is rewritten when it is built. Source: plan lines 3118-3121.
- What is kept: on Kubernetes the volume claims of PostgreSQL and the object store (`kubernetes.mdx` lines 669-670 and 719-720); on Compose the two named volumes (`compose-deployment.mdx` lines 1589-1591). Whether a given release reads them depends on that release (`kubernetes.mdx` lines 722-724).

### Before you upgrade (steps; the order is a dependency)

1. Read the release notes and check whether the release needs a fresh installation (`kubernetes.mdx` lines 723-724).
2. Ask everyone who starts syncs to stop, then check each run with `infrahub-sync runs show RUN_ID` until `execution_state` is `completed`, `failed`, `cancelled`, `abandoned` or `interrupted`. Replacing the worker ends the run it executes. A live worker says nothing about idleness. Source: `compose-deployment.mdx` lines 1527-1539; `kubernetes.mdx` lines 646-657.
3. Keep a copy of anything needed outside the installation (`compose-deployment.mdx` lines 1599-1600).
4. If a write ended without a record of what reached the destination, follow "Recover a failed sync" first (`compose-deployment.mdx` lines 1667-1708).

### Choose and pin the release

- Compose: set `VERSION` in `.env`, and prefer the `docker-compose.yml` of the same release. A file from another release can expect services, settings or a schema that an older image lacks (`compose-deployment.mdx` lines 774-806; `docker-compose.yml` line 185). A variable exported in the shell overrides the same name in `.env` (`compose-deployment.mdx` line 255).
- Kubernetes: the chart version and the release it deploys (`appVersion`) are two numbers. Set `image.tag` to run another release (`kubernetes.mdx` lines 632-642).
- Upgrade the CLI to the same release: an earlier CLI cannot read some responses of a newer Sync API; the command stores its result and then fails (`day-2-operations.mdx` lines 97-99). Link: "Install the CLI" (`get-started/install.mdx`).

### Run the upgrade (tabs)

- Compose: `docker compose up -d --wait`. Compose recreates only services whose image changed, and `sync-bootstrap` runs again and applies the Prefect deployment before `sync-api` starts. Source: `day-2-operations.mdx` lines 73-74 and 89-96.
- Kubernetes: `helm upgrade ... --wait --wait-for-jobs --timeout 10m` with the same values file; the volume claims are kept (`kubernetes.mdx` lines 659-670). Then the short list above (Job hash, Sync API pod waits, no requests until the command returns).

### Replace the installation with a fresh one (tabs, with a danger notice)

- Compose: `docker compose down --volumes --remove-orphans`, then `docker compose up -d --wait`. Nothing asks for confirmation and nothing can undo it. `.env` stays. Source: `compose-deployment.mdx` lines 1587-1612 and 1620-1623.
- Kubernetes: uninstall, delete the volume claims, install again (`kubernetes.mdx` lines 732-760).
- Register each sync configuration again. Set `COMPOSE_PROJECT_NAME` in `.env`: moving or renaming the directory starts a different, empty installation (`compose-deployment.mdx` lines 1609-1612).

### After the upgrade

- Check health ("Check health"). After a fresh installation, register each configuration again. After an upgrade that kept data, read a retained configuration with `infrahub-sync configs show CONFIG_ID --version VERSION` and compare it with the copy saved before (`compose-deployment.mdx` lines 1573-1585).

## Not on this page

- Notes for the release that reports plan problems (`day-2-operations.mdx` lines 80-117): the notes of that release (plan line 3153, recommended).
- Upgrading from `credentials.bearerTokens` (`kubernetes.mdx` lines 700-715): removed with the other notes about earlier builds.
- A write with an unknown result: "Recover a failed sync".

## Text to remove while merging (alpha wording)

- "V3 releases are test versions" (`day-2-operations.mdx` line 124); the heading "Resetting this alpha to a fresh deployment" (`compose-deployment.mdx` line 1614, linked from `day-2-operations.mdx` line 127, `kubernetes.mdx` line 730 and `troubleshoot.mdx` line 41); "During the alpha" (`kubernetes.mdx` line 723); the paragraph about an earlier alpha that ran Prefect from the Prefect image (`compose-deployment.mdx` lines 1629-1640); the section "A deployment of an alpha with plan approval" (`compose-deployment.mdx` lines 1642-1665). Each inbound link changes in Step 8.
- The plan's line numbers (plan lines 3158-3159) differ from the current files; the list above uses the current ones.

## Corrections ledger

- None yet in this session.

## Source mapping

| Section | Open these before drafting |
| --- | --- |
| Warning, what is kept | `day-2-operations.mdx` lines 71-133; `compose-deployment.mdx` lines 1587-1665; `kubernetes.mdx` lines 717-730; `platforms-and-limits.mdx` lines 40-56 |
| Before you upgrade | `compose-deployment.mdx` lines 1525-1539 and 1667-1708; `kubernetes.mdx` lines 644-657 |
| Choose the release | `compose-deployment.mdx` lines 774-806; `kubernetes.mdx` lines 632-642; `day-2-operations.mdx` lines 97-99 |
| Run the upgrade | `day-2-operations.mdx` lines 71-96; `kubernetes.mdx` lines 659-698 |
| Fresh installation | `compose-deployment.mdx` lines 1587-1627; `kubernetes.mdx` lines 732-760 |

## Gate summaries

### Gate 0: triage

- Kind of work: reorganizing existing docs, a merge of three procedures into one page. The plan is the outline.
- Gap that matters: the plan states that a backup and an in-place migration do not exist; no source describes the planned design, so the page names them as planned and nothing more.
- Pull requests: one for the section, to confirm.
- Rules read since the skill started: shared reads, listed in `dev/specs/docs/deploy-install-overview.md`, Gate 0.

### Gate 2: audit

- Pages read: `day-2-operations.mdx` lines 47-175; `compose-deployment.mdx` lines 774-807 and 1525-1724; `kubernetes.mdx` lines 630-770; `platforms-and-limits.mdx` in full.
- Inconsistency: three pages describe the same reset and each links to the heading "Resetting this alpha to a fresh deployment". The page merges them.
- Rules read since the last gate: none new.

### Gate 2.5: spec review

- Placement: Maintain & upgrade, how-to; matches the navigation map. The category has `v2-to-v3` only today (`sidebars.ts` lines 110-116), so the page is added there. It is a single page, not a hub.
- Merge: the plan already treats the three pages as one move. No missing spoke except "Back up and restore Infrahub Sync", which is planned and not written (plan line 3164).
- Rules read: none new.

### Gate 2.7: comparable docs and gaps

- Comparable page: Infrahub's `upgrade/overview.mdx` (plan line 3108): what to do before an upgrade, then what the upgrade does. The outline follows that order.
- Adjacent page the reader could confuse: "Move from V2 to V3" (a switch of product lines, a fresh installation) against this page (a move between V3 releases). One sentence settles it. Source: `get-started/install.mdx` lines 9-13.
- Sourceable: every step above. Not sourceable: question 2 (alpha-only refusals) and question 3.
- Rules read: none new.

### Gate 3: outline

- Pattern: single-page merge with tabs. Steps are numbered only in "Before you upgrade", where the order is a dependency.
- Rules read: none new.

## Open questions

1. Is this page written for the first 3.0 release, so alpha wording and the product-database refusal are removed, or does it also cover the alpha? The plan removes text written before release ([plan lines 3158-3159](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
2. The Sync API refuses to start on a product database that an earlier alpha created, because of the approval columns ([`infrahub_sync/product_store/store.py` lines 536-546](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/infrahub_sync/product_store/store.py#L536-L546)). Does any 3.0 final release need to document this refusal? Not known.
3. Which 3.x release, if any, is the first that needs a fresh installation, and where do its notes say so ([plan line 3113](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93))? Not known.
4. Is the Kubernetes tab written before the Helm chart is published ([plan line 3162, same open question 5 as the other pages](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93))?

## Gate summaries after drafting

### Gate 9: pre-PR audit

- Page: `docs/docs/deploy/maintain/upgrade.mdx`. Written at the path of this outline; the sidebar entry, removals and redirects are left for the merge.
- Factual pass: each claim was checked again against the current Compose, Kubernetes and day-2 pages, and the password length and encryption key size against `infrahub_sync/service/settings.py` lines 76-91. The "VERSION exported in the shell" claim is sourced at compose-deployment.mdx line 255.
- Placement pass: path and section match this outline and the navigation map (Deployment & Management).
- Customer-data pass: no customer or personal names; example host `s3.example.com` only. The plan line that cites a customer call is not carried onto the page.
- Voice, terminology and naturalness passes: counts and path in `upgrade` checks file named in `deploy-a.pr.md`. Corrections ledger: no corrections made in this session.
- Thin-input tell: the situation paragraphs are reasoned and marked with TODO comments.
- Build passed, rumdl and Vale clean (3 pages).
- Rules read: the Draft, Build and Ship rows of the required reads (listed in `deploy-a.pr.md`).

### Gate 10: PR description

- Written once for the group at `dev/specs/docs/deploy-a.pr.md`.
