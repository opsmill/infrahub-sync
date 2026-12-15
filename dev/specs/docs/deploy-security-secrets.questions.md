# Open questions: Protect stored credentials and secrets

Page: `docs/docs/deploy/security/secrets.mdx`. Each question is also a TODO comment on the page.

1. Which credential does a worker receive at each stage when the destination is not Infrahub (Peering Manager, #479), and is it stored the same way? Not known. Who can supply it: the product owner. Source: plan entry "Protect stored credentials and secrets", last corrections.
2. Is a procedure to rotate the database and object store credentials planned? The page says no tested procedure exists. Who can supply it: the product owner.
3. Can the internal checkpoint of a run, which Infrahub Sync stores without replacing values and never serves, hold a credential value? This decides who may read the object storage. Who can supply it: a maintainer of the product store. Source: `docs/docs/reference/durable-product-records.mdx` lines 458-472 and 564-572.
4. Does hiding values of any length (SYNC-82) ship before 3.0? Who can supply it: the product owner.
5. Does the Ingress or the Gateway API route of the Helm chart expose the worker routes? The chart is not published; the answer is read from the templates of infrahub-helm PR 129 only. Who can supply it: a maintainer of the Helm chart.
