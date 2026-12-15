# Open questions: Configure Infrahub Sync

1. Does the Kubernetes tab stay until the Helm chart (opsmill/infrahub-helm pull request 129) is published? The tab is written from the chart on branch `feat/infrahub-sync-chart` (`appVersion` 3.0.0a5). Who can answer: the product owner. A TODO stays on the page.
2. How does a team on Docker Compose use its own PostgreSQL server, and leave out the bundled `postgres` service? The Compose file has no switch for it, and no page lists the roles and databases the server needs there. Who can answer: a maintainer. A TODO stays on the page.
3. Is there a tested procedure to change the password of a PostgreSQL role after the first start, on Compose or Kubernetes? The earlier Kubernetes page ran `ALTER ROLE`; the day-2 page says no rotation procedure is tested. The page states the effect and keeps a TODO. Who can answer: a maintainer.
4. Which Infrahub version was tested last, 1.10.6 or 1.11.9? This page no longer names a version; `platforms-and-limits.mdx` and `proposed-change.mdx` do. Already on the question page.
