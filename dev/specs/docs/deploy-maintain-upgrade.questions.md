# Questions: Upgrade Infrahub Sync

Not repeated here: the four questions already in the Notion page of open questions, "Upgrade Infrahub Sync" (alpha or 3.0 only; the refusal of an earlier database; the first release that needs a fresh installation; the Kubernetes tab). This round answered the second from the code: the start-up job refuses the database of any earlier alpha (`infrahub_sync/product_store/store.py` lines 549-566, `infrahub_sync/service/bootstrap.py` lines 413-424).

New questions:

1. Which release is the first to refuse a database of an earlier alpha, and where do its notes tell the reader? The code at branch head is 3.0.0a7, which is not published; 3.0.0a6 predates the removal of plan approval. A maintainer can say when the release is published. The page keeps a TODO.
2. Where do the stop, restart and configuration-check procedures for Compose belong? They were on this page only, and `deploy/troubleshoot.mdx` and `dev/knowledge/sync-architecture.md` link to them (anchor `stop-restart-and-reset`). The plan lists no page for them. This round kept them on this page.
3. How does a Kubernetes reader stop and restart an installation? No source in the repository says. The section "Stop, restart and reset a Compose deployment" is limited to Compose.
