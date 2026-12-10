# Outline: Troubleshoot a deployment (`docs/docs/deploy/troubleshoot.mdx`)

Plan entry: plan.txt line 3400 (marked `[merge]`). Page type: reference, with a table of symptoms, causes and actions for each stage. Kind of work: rewrite (94 lines before; the new page is longer because each table has a Cause column). The page title changes from "Compose operator troubleshooting" to the plan title.
Gate summaries (the user is not available):

- Step 0 triage: rewrite in place; the sidebar entry `deploy/troubleshoot` is unchanged.
- Step 2 audit: the old page was bullets and two-column tables. Two of its links were broken or pointed at alpha headings: `recover.mdx#reconcile-a-write-with-an-unknown-outcome` does not exist (the heading is "Check the changes with an unknown result"), and `upgrade.mdx#resetting-this-alpha-to-a-fresh-deployment` is alpha content. The plan removes the `operator.env` and `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` entries (earlier builds) and the alpha entry.
- Step 2.5 and 2.7: the plan entry is the approved structure. No Notion access.
- Test impact: `tests/compose/test_documentation.py` asserted the `operator.env` and `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` text on this page. The test is narrowed to the facts that remain (the CLI token and the `admin` token).

## Reader and situation

- Reader: the person who installs or runs Infrahub Sync, when the installation does not start, a service stops, or the CLI cannot connect.
- Reader question: Infrahub Sync does not start or does not answer. What is wrong, and what do I do?

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Check the state first | Health, then the log of the service, then the finding code. | old page lines 10-20 |
| 2 | Failures before the start | Table (symptom, cause, action), five rows. | old page lines 22-30 |
| 3 | Failures after the start | Table, six rows. | old page lines 32-45 |
| 4 | CLI failures | Table, four rows. | old page lines 47-88 |
| 5 | Kubernetes | TODO until the Helm chart is published. | plan item 5 |
| 6 | Problems when you register or run a sync | `credential-not-found`; a worker on another container network (TODO: only the development stack's action is sourced). | tutorials/netbox-demo-to-infrahub.mdx lines 482-512 |
| 7 | When a write may have reached the destination | Do not repeat it; link to the recovery page. | old page lines 90-94 |

Left out: the local development stack (contributor documentation), the meaning of each finding code (the reference page), and data problems (adapter pages and the Mapping section).

## Open points

- The action for a worker on another container network on a Docker Compose installation.
- The Kubernetes section.
