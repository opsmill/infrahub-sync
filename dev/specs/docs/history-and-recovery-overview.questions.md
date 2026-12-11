# Open questions: Sync history and recovery overview

Questions already in the Notion list (431228b83025818b8433e058f7561c5f) are not repeated here. Each question below is for the person named.

1. Product owner: should this page describe V2 at all? The plan says V2 saved no result and a failed sync could only be run again. The V2 code (`origin/main:infrahub_sync/cache/sidecars.py:69-76`, `cli.py:146,244,322`) writes a `run.json` with `status`, `mode`, `summary` and `finished_at` to the local cache and can `apply` a cached plan. The page now states the `run.json` fact and a TODO marks the question.
2. Maintainer: in which release is an upgrade that keeps the history available? `deploy/maintain/upgrade.mdx` says it is planned and not available; no release is named. A TODO on the page keeps this.
3. Maintainer: the earlier outline asked which phase a reader sees for a write that failed. The code gives `<stage>-failed` with outcome `failed` when the failing operation is known not to have written, and `<stage>-interrupted` with outcome `ambiguous` otherwise (`service/flow.py:2403-2477`). The page names outcomes only; the phase names stay on "Recover a failed sync", which keeps its own TODO about them.
4. Section owner: `recover.mdx` still names the ticket INFP-650 in "What is planned". The overview no longer does, because a reader cannot open it. Decide whether the recover page follows.
