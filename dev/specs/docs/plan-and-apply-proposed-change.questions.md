# Open questions: Review changes in a Proposed Change

1. Which Infrahub documentation pages describe reviewing, approving and merging a Proposed Change? The page links the Infrahub version control topic that the tutorial already uses. Not verified here (no web access from the page work). Owner: Infrahub documentation owner.
2. Does an account limited to the listed permissions work? Only an administrator account was tried on Infrahub 1.11.9. Owner: a maintainer.
3. May the page say that branch review for syncs that you start is planned (INFP-655)? Owner: product owner.
4. Which Infrahub web interface path leads to the Proposed Change of a run? The page gives "Proposed changes" in the left navigation (from the tutorial, step 10); no link from the schedule page to Infrahub exists.

## Round 2 outline notes

Second pass, 2026-12-10. Scope unchanged from the outline (how-to, one page). Changes: removed the section "Which proposed changes a schedule leaves alone" and merged its unique facts (failed run, kept states) into "Before the next scheduled run"; added interface tabs for the switch; added the destination and declared-branch limits, the plan with only deletes, the unreadable-state failure; corrected the `main` requirement.
Rules read: all of the Start, Research, Plan, Draft, Build and Ship rows. Not read: `02-workflow/step-2.5-spec-review.md` (plan entry is the approved structure), `03-patterns/overview-page-content.md` (a how-to, not a capability page), `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change).
