# Open questions: View sync history

The five questions of the earlier round are answered from the code (see the outline). Not re-asked.

1. Retention statement. The page says that no setting and no code deletes the record, plans or files, and that the log lasts until Prefect deletes the flow run (`durable-product-records.mdx:453-456`). The roadmap says records are kept until a retention policy exists. Who can confirm: the product owner, whether the page should name the planned policy.
2. Placement of the Prefect subsection "What a flow run of Infrahub Sync shows in Prefect". It is about 65 lines of operator detail on a how-to page for finding syncs. Who can decide: the coordinator, whether it moves to `deploy/observe/logs.mdx`, with redirects of the two anchors that `recover.mdx` and `external-schedulers.mdx` use and a change to `tests/test_run_events_docs.py`.
3. Does a manual `runs resume` write an `infrahub_sync.run.accepted` event? The HTTP API reference lists only plan, sync, verify, apply and cancel. The page lists those and does not claim an event for resume. Who can supply it: a maintainer of the Sync API.
