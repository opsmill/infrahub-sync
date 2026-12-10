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
