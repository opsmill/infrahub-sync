# Open questions: Sync without a review step

1. When should a reader choose a one-step sync rather than a reviewed plan? The current NetBox demo pages no longer state it; an earlier version of the tutorial did ("Choose it once you trust the mapping and no longer need to review each plan before it writes"). The product owner confirms or corrects the paragraph "When to sync in one step". Already on the Notion questions page.
2. Should the web interface offer Apply for a sync that stopped after its plan? The run page offers Apply only when the outcome is `planned` (`frontend/src/features/runs/RunPage.tsx` 322-325, 367), and a stopped sync has the outcome `left-out-review-required`, so the reader can apply it only with the CLI or the HTTP API. The product owner says whether that is intended. New.
3. Resolved from the code, no longer open: the confirmation for a destination without branches (names the destination and address, no branch); an HTTP API request example; the exit codes.
