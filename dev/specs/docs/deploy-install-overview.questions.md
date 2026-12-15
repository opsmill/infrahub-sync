# Questions: Choose Docker Compose or Kubernetes

Already in the Notion open-questions page, not re-asked: whether Kubernetes is described before the chart is published; whether the situation in the opening is right.

New:

1. The chart README (opsmill/infrahub-helm#129) and `get-started/install.mdx` line 158 say the chart waits for a release that holds the Prefect server, the start check and `tini`. Release 3.0.0a6 (26 November 2026) holds them. Should the chart's `appVersion` move from 3.0.0a5 to 3.0.0a6, and should the note on the install page change? Who can answer: the maintainer of the chart.
2. The chart does not set or unset `INFRAHUB_SYNC_WEB_DIRECTORY`, and the image sets it (`development/Dockerfile` line 184), so the Sync API pod probably serves the web interface. Not tested on a cluster, so the page does not say it.
