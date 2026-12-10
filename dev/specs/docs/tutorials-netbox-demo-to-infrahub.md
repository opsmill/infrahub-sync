# Outline: Sync the public NetBox demo into Infrahub

Page: `docs/docs/tutorials/netbox-demo-to-infrahub.mdx`. Plan entry: plan.txt line 894. Kind of work: rewrite of an existing tutorial. Pattern: scenario tutorial, one running example (the NetBox demo into the branch `netbox-import`), a check after each step, a summary and next steps (model: Infrahub `learn/tutorials/build-your-first-schema.mdx`).

## Decision

- The page passes the tutorial test: one scenario, one running example, a result the reader can check, a closing summary (plan.txt line 374). Source: `tutorial-shape-test.md` was not read for this rewrite; the plan states the verdict.
- Reader: a person who wants to learn each part of Infrahub Sync by doing each step once (plan.txt lines 898-900).
- Length target 350 to 450 lines (plan.txt line 928). The old page has 579 lines; the new page has 395.

## What the audit found in the old page, and what changed

1. The tutorial never installed the NetBox adapter. At this branch head, registration is refused with `missing-adapter` until an active version exists (`docs/docs/integrations/netbox.mdx` lines 23-39), and `dev.start` does not install one (only `dev.demo` and `dev.smoke` do, `tasks/dev.py` lines 1380-1412 and 1707-1731). The old steps would have stopped at registration. New "Step 6: Install the NetBox adapter", using the commands of the NetBox adapter page. The tag `netbox/v1.0.1` is marked in the adapter page as to be confirmed (TODO in the page).
2. "dry-run diff" and "review the diff" (old lines 304 and 446) used V2 names. The page now says plan.
3. "A sync project is a directory..." (old line 234) used the old term and the V2 file layout. The page now says sync configuration, and names the file `sync-configuration.yml`.
4. The code blocks were not indented under their numbered steps. The page uses "Step N" headings with paragraphs, so no list contains a code block.
5. "Preview the changes" (old line 302) is now "Create a branch and a plan".
6. Links to "Run a first sync" on the development stack page and "Create a sync project" were replaced (plan.txt line 935).
7. The old sections "Preview NetBox data..." tip box pointed at the two pages that the plan removes. Replaced by two links in the opening.

## Sections

Opening, prerequisites, warning on public data, steps 1 to 10, "What each step did" (plan.txt lines 907-910), "Stop the local services", "When a run fails", "Troubleshooting", "Next steps".

## Moved or left (plan.txt line 927)

- The troubleshooting section (old lines 479-564) should go to "Troubleshoot a deployment" and "Recover a failed sync". `docs/docs/deploy/troubleshoot.mdx` links to this section and holds none of its entries, and it is another group's page. The section stays here, with its anchor `troubleshooting`, shortened.
- The section about an apply that stops while writing (old lines 372-384) is replaced by one sentence and a link to "Recover a failed sync", which covers the cases (`docs/docs/history-and-recovery/recover.mdx`, "Resume the sync").
- "When a run fails" (old lines 347-370): the plan says its destination is not decided. It stays, with a TODO.

## Open items

- Whether the Sync service starts from the container image (plan.txt line 933): not decided. TODO in the page.
- The branch `feature/v3-develop` in the clone command: TODO(release).
- Whether Peering Manager or other destinations matter here: no.
