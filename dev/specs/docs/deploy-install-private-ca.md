# Outline: Trust a private certificate authority (`docs/docs/deploy/install/private-ca.mdx`)

Plan entry: plan.txt line 2861 (marked `[merge]`; the merged content is already on the page). Page type: how-to, with a tab for Docker Compose and a tab for Kubernetes. Old length 151 lines.
Gate summaries (the user is not available):

- Step 0 triage: rewrite in place, with a new title ("Trust a private certificate authority", the plan title; the old title was "Use custom CA certificates").
- Step 2 audit: the facts of the old page agree with `infrahub_sync/service/trust_store.py` (suffixes `.pem` and `.crt`, private key refusal, bundle log lines, trust variables that are already set win, `INFRAHUB_SYNC_CA_DIRECTORY`) and with `docker-compose.yml` lines 71 and 86 (mount at `/etc/infrahub-sync/ca`). The old page began with the CLI and the worker as environment variables, and put the Compose procedure after four explanation sections.
- Step 2.5 and 2.7: the plan entry is the approved structure. No Notion access, so the situation paragraph rests on the plan entry only.

## Reader and situation

- Reader: the person who runs Infrahub Sync, when a source system, Infrahub or the team's object storage presents a certificate that the company's own certificate authority signed, and a sync fails on the certificate check.
- Reader question: how do I make Infrahub Sync trust the certificates of our own certificate authority?
- Situation (plan, sourced from the capabilities page and the roadmap, which I could not open): with V2 teams forked an adapter to trust their certificates. The page tells the reader which part needs the certificate, so they do not turn off certificate checks.

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Opening | Which parts open which connections (table): CLI to the Sync API only; the worker to source systems, Infrahub and object storage; the Sync API to object storage and, when it validates against a branch, to Infrahub; the start-up job to object storage; adapter installs (Git server, package indexes). | old page lines 8, 47-55; plan item 1 |
| 2 | Trust a private certificate authority (anchor kept) with tabs | Compose: directory, `INFRAHUB_SYNC_CA_CERTIFICATES`, restart. Kubernetes: `caCertificates` values. | old page; docker-compose.yml |
| 3 | Rules for the certificate files | Public certificates only, `.pem` or `.crt`, readable by user 10001, key identifiers (Python 3.13 strict mode). | trust_store.py; old page |
| 4 | Where the certificate is used | Infrahub, object storage, six adapters; IP Fabric and Slurp'it unknown (TODO). | old page lines 38-41 |
| 5 | Trust the Sync API in the CLI | `SSL_CERT_FILE`, not `REQUESTS_CA_BUNDLE`. | client.py (httpx); old page |
| 6 | Certificate checks and `verify_ssl: false` | Short warning. | old page lines 57-63 |

Left out: the trust variables for a worker that runs outside the Compose file (plan says removed).

## Open points

- IP Fabric and Slurp'it adapters: not known (TODO in the page, question in the group questions file).
- Whether the list of adapters changes when Infrahub Sync writes to destinations other than Infrahub.
- The Kubernetes tab waits for the published Helm chart.

## Round 2 (full pass) - gate summaries

- Step 0: smaller update to an existing page (rewrite already merged); route Step 1, 2, 2.7, 3. One pull request, local branch only.
- Step 2 audit: read the whole page. Found: (1) step 3 told the reader to run `docker compose restart` after editing `.env`, which does not read a changed `.env` (configure.mdx lines 110, 949); changed to `docker compose up -d --wait`, with `restart` kept for changed files in a named directory. (2) the table omitted the worker's call to the Sync API (`credential_client.py` lines 23-24) and the Sync API's read of Proposed Change states. (3) the Kubernetes link pointed at a heading that does not describe a restart. (4) no description of what a failed certificate check looks like. Anchors kept: `trust-a-private-certificate-authority`, `a-custom-ca-on-a-compose-deployment`.
- Step 2.7 (comparable docs: the Infrahub private-ca page named in the plan; Compose and Helm docs for CA mounts): the plan's items 1 to 6 are all present. Code accuracy pass: `trust_store.py` (private key scan of every file, several certificates per file, public roots from `certifi`), `docker-compose.yml` lines 71-86, 403, chart of infrahub-helm#129 (`values.yaml` caCertificates, `_validation.tpl` line 122, `_helpers.tpl` 239-261 and 515-560), `failure_cause.py` 226-244 and 738-741, `cli.py` `_echo_failure_record`, adapters repo `origin/main`, `ipfabric` 8.2.0 and `niquests` 3.21.3, `slurpit-sdk` 0.9.158 and `httpx` 0.28.1 (wheels read, not run).
- Resolved from code: the destination TODO (Infrahub and Peering Manager destinations use the SDK and `requests`); the IP Fabric and Slurp'it TODO (library reads variables; untested). Left: Helm chart publication, an untested server run, and IP Fabric with `verify_ssl: false`.
- Step 3: scope is the changes above; sections unchanged in order, plus "Recognize a certificate failure". Why-layer sourced from the plan entry only.
- Rules read since the last gate: 01-principles/gate-discipline, 02-workflow/step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.7-content-audit, 04-infrahub/domain-lifecycles, 01-principles/no-customer-pii, corrections-ledger, 02-workflow/step-3-outline, 04-infrahub/docs-navigation-map, 01-principles/product-terminology, 02-workflow/step-4-create-files, 01-principles/voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, 02-workflow/step-6-build-verify, step-8-cross-reference, 01-principles/audit-rigor, spec-drift, 02-workflow/step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push. Not read: 03-patterns/overview-page-content and comparison-page (the page is a how-to, not an overview or comparison), the pattern files, tutorial-shape-test (no tutorial), step-2.5 (no recommendations doc beyond the plan entry, checked at Step 3), step-5 and step-7 (no sidebar or URL change).
