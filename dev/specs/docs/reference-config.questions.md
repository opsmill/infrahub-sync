# Open questions: Sync configuration reference

- Should readers declare `omissions`? It is accepted and only produces the findings `intentional-omission` and `omission-contradicts-mapping`. Already asked in the reference group list (reference.questions.md) and the Notion page.
- What does a plan report for a kind in `order` that has no `schema_mapping` entry? Not found in code without running a plan. New.
- Are the flags other than `SKIP_UNMATCHED_*` meant to stay without effect? The code reads flags only in the comparison. Part of Notion question 18.
