# Outline: Supported platforms and limits (`docs/docs/deploy/install/platforms-and-limits.mdx`)

Plan entry: plan.txt line 2921. Page type: reference. Kind of work: rewrite (80 lines before). Target length: 50 to 80 lines.
Gate summaries (the user is not available):

- Step 0 triage: rewrite in place; title unchanged. No moves to other pages.
- Step 2 audit: the old page mixes a source build, two "does not do" lists that repeat the product limits, and a link to an issue number. The facts about platforms agree with `.github/workflows/ci-docker-image.yml` (both platforms smoke-tested before a tag is applied) and with the old page for Compose 2.24 (the inline `configs` entry).
- Step 2.5 and 2.7: the plan entry is the approved structure. Sources: the old page, the plan entry, the code. No Notion access.

## Reader and situation

- Reader: a person who checks whether Infrahub Sync fits their environment before installing it, or who checks a limit after a sync did something they did not expect.
- Reader question: does Infrahub Sync run on my platform, which versions of Infrahub, NetBox and Nautobot were tested, and what does it not do?

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Platforms | amd64 and arm64 image; only amd64 tested on a server with nothing else installed (capabilities page, via the plan); Compose 2.24 or later; Docker Desktop on macOS runs arm64 but is not tested. | old page lines 9-26 |
| 2 | Kubernetes (the link in `get-started/demo.mdx` now points at `#kubernetes`; Vale refuses the old anchor id) | One Sync API and one worker tested; Ingress or Gateway API with TLS not tested on a cluster; OpenShift not tested; fixed user IDs. | old page lines 44-47, 72-80 |
| 3 | Tested versions (anchor `measured-versions` kept) | Table: Infrahub 1.10.6, NetBox 4.6.10, Nautobot 2.4.41 with `depth: 1`. They come from the tutorials, not an automated test. | old page lines 28-38 |
| 4 | Limits of what a sync does (anchor `product-limits` kept) | Deletions are listed, never applied; a sync cannot remove a single relationship (TODO: another page contradicts it); a schedule writes to a review branch or the target branch; no notification. | old page lines 48-58 |
| 5 | Limits of the installation | No verified upgrade, migration, return, backup or restore. | old page lines 53-54 |
| 6 | Size | About 88,000 records stop before apply (TODO: limit not known). | plan item 6; best-practices.mdx TODO |

Corrections: the "no web interface" line for Kubernetes is dropped (the plan lists it as wrong); the condition that writing to the target branch needs an installation without approval is dropped (plan approval is removed); the source-build and the issue-number lines are dropped.
`get-started/demo.mdx` still says that Kubernetes has no web interface and links the kept anchor; that sentence belongs to another page (see the group questions file).

## Open points

- Tested Infrahub version: 1.10.6 here and 1.11.9 on `configure.mdx`; for the maintainers.
- Which destinations and versions will be tested when Infrahub Sync writes to other systems.
