# Outline: Configure Infrahub Sync

- Page: `docs/docs/deploy/install/configure.mdx` (new file, merged from existing pages). Plan entry: [plan.txt lines 2802-2859](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
- Kind of work: reorganizing existing docs (a merge). The facts are in `compose-deployment.mdx` and `kubernetes.mdx` under `docs/docs/deploy/install/`.
- Page type: how-to, with a tab for Docker Compose and a tab for Kubernetes. Proposed length: 150 to 220 lines. Each setting is named once and linked to "Service settings"; one short example per tab; no full `.env` file.
- Branch: `docs/outline-section-deploy-a`. One pull request for the section (to confirm).

## Decision

- Scope options:
  - Asked for: a new page with six topics from the plan (about 150 lines).
  - Fuller: also move the text that today sits in the 1,700-line Compose page and the Kubernetes page out of them, so the two pages stop carrying settings. About 150 lines removed from `compose-deployment.mdx` lines 88-184, 283-324, 481-548 and from `kubernetes.mdx` lines 348-400, 493-572.
- Recommendation: the asked-for scope for this page; the removals are Step 8 work in the same pull request, so that no setting is described in two places. Reason: the plan says each setting is named once (plan line 2853), and two copies would drift.
- Open: whether the Kubernetes tab is written before the Helm chart is published (question 2).

## What the research changed

- Tabs are right here, because the task is the same on both installations and the reader picks a tool (`rules/03-patterns/comparison-page.md`, "Table, prose, or tabs"). The inputs and the result are the same; only the file differs.
- The plan lists the work pool setting under two names (plan line 2855). Code settles it: `docker-compose.yml` reads `INFRAHUB_SYNC_WORK_POOL` from `.env` (lines 75 and 358) and gives the services `INFRAHUB_SYNC_SERVICE_WORK_POOL` (`infrahub_sync/service/deploy.py` line 20). The Kubernetes value is `settings.workPool` (`kubernetes.mdx` line 357). The page uses `INFRAHUB_SYNC_WORK_POOL` on the Compose tab and `settings.workPool` on the Kubernetes tab, and does not name the service variable.
- Plan approval is removed (PR #471, ADR 0071; `dev/adr/0071-plan-approval-is-removed.md`; `changelog/+remove-plan-approval.removed.md`). The current `compose-deployment.mdx` no longer lists `INFRAHUB_SYNC_REQUIRE_APPROVAL` in its settings table (lines 149-182). The page names no approval setting. The Helm chart's `settings.requireApproval` is in the chart repository and is not checked here (question 3).
- Since the plan was written, the Compose page gained settings for adapter installs (`compose-deployment.mdx` lines 173-175 and 588-723). The decision "pages do not mention adapter environment variables" applies: this page lists none of them (question 4).

## Section plan

Paths relative to `docs/docs/`.

### Opening (2 to 4 lines)

- Some defaults fit only a trial. The internal passwords of PostgreSQL, Prefect and the object storage are written in a public file, and automatic resume is off. A team that keeps real data changes them before the first start. Source: `deploy/install/compose-deployment.mdx` lines 119-131, 177; plan line 2808.
- Why before the first start: PostgreSQL sets a role's password only when it creates the role. Source: `compose-deployment.mdx` lines 128-131.

### Where each installation reads its settings

- Compose: `.env` beside `docker-compose.yml`. Kubernetes: the Secret named in `credentials.existingSecret` for credentials, and the values file for other settings. Source: `compose-deployment.mdx` lines 88-92; `kubernetes.mdx` lines 144-147 and 348-352.
- "Service settings" lists every setting (plan line 2810). Link target: `reference/` page named "Service settings" in the plan (plan line 3852); path not known (question 5).

### The three required values

- The `admin` password (12 to 1,024 characters of valid UTF-8, `infrahub_sync/service/settings.py` lines 88-91), the encryption key (32 bytes after base64 decoding, `settings.py` lines 76 and 286-298; it cannot be changed later, `compose-deployment.mdx` line 104), and the token of the `worker` account. Docker Compose does not start without them (`compose-deployment.mdx` lines 90-97).
- The tokens and passwords of source and destination systems are not settings. An administrator stores them in Infrahub Sync (`compose-deployment.mdx` lines 111-112). Link: "Store source credentials".

### Replace the internal passwords

- One short list of the variables: `INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD`, `INFRAHUB_SYNC_PRODUCT_PASSWORD`, `INFRAHUB_SYNC_PREFECT_PASSWORD`, `INFRAHUB_SYNC_PREFECT_AUTH_STRING`, `INFRAHUB_SYNC_S3_ACCESS_KEY`, `INFRAHUB_SYNC_S3_SECRET_KEY`. Source: `compose-deployment.mdx` lines 133-140. Question 6: the plan names three internal passwords (plan line 2820); the file has six values. The page follows the file.
- A password in a connection string must be URL-safe, or the reader sets the whole connection string (`compose-deployment.mdx` lines 144-147).
- Handle `.env` as a secret: readable by its owner only, never loaded into a shell with `source`. Source: `compose-deployment.mdx` lines 182-256 (the generator example) and `deploy/observe/day-2-operations.mdx` lines 170-171.

### The `admin` account

- The installation creates `admin` from the environment, and applies its password at each start (`compose-deployment.mdx` lines 114-117). To change the password or token, edit the value, then run `docker compose up -d --wait --no-deps sync-api`; `docker compose restart` does not apply it (`compose-deployment.mdx` line 1570; `day-2-operations.mdx` lines 151-157). Kubernetes: `kubernetes.mdx` lines 327-347.
- Link: "Manage accounts".

### Use the team's own PostgreSQL and object storage

- PostgreSQL: set the whole connection string (Compose, `compose-deployment.mdx` lines 144-147), or on Kubernetes turn off the bundled PostgreSQL and create the roles and databases (`kubernetes.mdx` lines 493-536).
- Object storage: point the settings at an S3-compatible store; on Compose set `INFRAHUB_SYNC_BUNDLED_OBJECT_STORE=0` (`compose-deployment.mdx` lines 481-499). The store must refuse a second write with `If-None-Match: *` (`compose-deployment.mdx` lines 530-548). Only Silo was tested, outside the deployment (`compose-deployment.mdx` lines 546-548). Kubernetes: `kubernetes.mdx` lines 538-572.
- Moving to another store does not copy earlier plans and run files (`compose-deployment.mdx` lines 546-549).
- Note on the plan text: the plan says the store "must accept conditional writes". The page says what the code checks: the first write succeeds and the second is refused (`compose-deployment.mdx` lines 530-538).

### Automatic resume

- Off by default. Compose: `INFRAHUB_SYNC_AUTOMATIC_RESUME` in `.env` (`compose-deployment.mdx` line 177; `docker-compose.yml` line 300). Kubernetes: no value exists yet; set it through `api.extraEnv` (`kubernetes.mdx` lines 368-377). Link: "Recover a failed sync" for what it does (plan line 2837).
- Accepted values and the startup error for another value: left to "Service settings" (`compose-deployment.mdx` line 177).

### Apply a change and check it

- Compose: `docker compose up -d --wait` (`compose-deployment.mdx` lines 1569-1571). Kubernetes: `helm upgrade`; after a change to a Secret created by the reader, restart the pods that read it (`kubernetes.mdx` lines 364 and 387-395). Check the result on the Health page (plan line 2843).

## Not on this page

- The script that writes `.env` and the first start: "Install Infrahub Sync".
- Credentials of sources and destinations: "Store source credentials".
- Infrahub permissions a token needs for scheduled syncs: "Review changes in a Proposed Change".
- NetBox and Nautobot notes: the adapter pages. Upgrade notes for earlier builds: removed.
- Adapter install settings and their network: not on this page (decision), see question 4.
- Private certificate authority: its own page.

## Corrections ledger

- None yet in this session.

## Source mapping

| Section | Open these before drafting |
| --- | --- |
| Opening, required values, internal passwords | `compose-deployment.mdx` lines 88-184; `settings.py` lines 76-91 |
| `admin` account | `compose-deployment.mdx` lines 283-324; `kubernetes.mdx` lines 320-347; `day-2-operations.mdx` lines 135-171 |
| Own PostgreSQL and storage | `compose-deployment.mdx` lines 481-548; `kubernetes.mdx` lines 493-572 |
| Automatic resume | `compose-deployment.mdx` line 177; `kubernetes.mdx` lines 368-380; `day-2-operations.mdx` lines 194-295 |
| Apply and check | `compose-deployment.mdx` lines 1561-1571; `kubernetes.mdx` lines 348-397 |

## Gate summaries

### Gate 0: triage

- Kind of work: reorganizing existing docs, a merge of two long pages. The plan is the outline, so the route is Step 2.5.
- Gap: none that blocks. The situation is sourced to the shaping brief (plan line 2808).
- Repository: `opsmill/infrahub-sync`, Docusaurus, default branch `main`.
- Rules read since the skill started: shared with the other outlines of this group, listed in `dev/specs/docs/deploy-install-overview.md`, Gate 0.

### Gate 2: audit

- Pages read in full for this outline: the settings and reset parts of `compose-deployment.mdx` (lines 1-185, 481-548, 588-647, 774-807, 1525-1724), `kubernetes.mdx` (lines 1-40, 117-146, 348-402, 630-770), `day-2-operations.mdx` (lines 47-175), `platforms-and-limits.mdx`, `sidebars.ts` lines 84-126. Lines 185-480 and 650-773 of the Compose page and the rest of the Kubernetes page were read only by heading: this is stated, not hidden.
- Inconsistencies: the work pool setting has two names, resolved above; the plan line numbers (commit `7013bdf6`) differ from the current files, so every citation here uses the current line numbers.
- Tutorial-shaped parts: none.
- Rules read since the last gate: none new (shared reads).

### Gate 2.5: spec review

- Placement: Install & configure, how-to; matches the navigation map.
- Merge candidates: the settings text in the Compose and Kubernetes pages and this page share a name root; the plan already treats them as one move.
- Finding: the page needs an inbound link from the overview, the install pages and "Service settings"; Step 8.
- Rules read: none new.

### Gate 2.7: comparable docs and gaps

- Comparable page: Infrahub's `configure-infrahub.mdx` (plan line 2805). Not re-read; its shape (find the setting, set it in each installation, tabs) is in the plan entry.
- Adjacent Infrahub mechanism a reader could confuse: stored credentials of the Sync API (for sources and destinations) against `.env` values (for the installation). The page states the split in one sentence (`compose-deployment.mdx` lines 111-112).
- Domain lifecycle (configure): set, apply, check, rotate. Rotation of database and object store credentials has no tested procedure (`day-2-operations.mdx` line 149); the page says so in one sentence.
- Not sourceable, so asked: questions 1 to 6.
- Rules read: none new.

### Gate 3: outline

- Pattern: single-page merge with tabs.
- Rules read: none new.

## Open questions

1. Settings that affect writes to destinations other than Infrahub: which systems must the installation reach, and which credentials does it store? Not known ([plan line 2857](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
2. The Kubernetes tab waits for the Helm chart ([plan line 2859](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Is the tab written now, from `kubernetes.mdx` lines 348-400, or left out until the chart is published?
3. The Helm chart has `settings.requireApproval` (plan line 2856) and needs a change in the chart repository. Has the chart changed? Not checked; no source in this repository.
4. Pull request [#463](https://github.com/opsmill/infrahub-sync/pull/463) added adapter installs from a Git repository or an archive. The Compose file now sets `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` and a volume on `sync-worker` ([`docker-compose.yml`](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docker-compose.yml) and `compose-deployment.mdx` lines 588-723), and the worker reads package indexes through `INFRAHUB_SYNC_RUNTIME_INDEX_URL` (line 173). Does a team ever set these before the first start? If so, the decision not to mention adapter variables leaves them undocumented on every page.
5. What is the path of the "Service settings" page that this page links to ([plan line 3852](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93))? It is not in `docs/sidebars.ts` today.
6. The plan lists three internal passwords (PostgreSQL, Prefect, object storage); [`compose-deployment.mdx` lines 133-140](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/deploy/install/compose-deployment.mdx#L133-L140) lists six values, including the Prefect API credential and the two storage keys. Confirm that the page lists the six.

## Gate summaries after drafting

### Gate 9: pre-PR audit

- Page: `docs/docs/deploy/install/configure.mdx`. Written at the path of this outline; the sidebar entry, removals and redirects are left for the merge.
- Factual pass: each claim was checked again against the current Compose, Kubernetes and day-2 pages, and the password length and encryption key size against `infrahub_sync/service/settings.py` lines 76-91. The work pool setting is not on the page; the decision on its two names is in the outline.
- Placement pass: path and section match this outline and the navigation map (Deployment & Management).
- Customer-data pass: no customer or personal names; example host `s3.example.com` only. The plan line that cites a customer call is not carried onto the page.
- Voice, terminology and naturalness passes: counts and path in `configure` checks file named in `deploy-a.pr.md`. Corrections ledger: no corrections made in this session.
- Thin-input tell: the situation paragraphs are reasoned and marked with TODO comments.
- Build passed, rumdl and Vale clean (3 pages).
- Rules read: the Draft, Build and Ship rows of the required reads (listed in `deploy-a.pr.md`).

### Gate 10: PR description

- Written once for the group at `dev/specs/docs/deploy-a.pr.md`.
