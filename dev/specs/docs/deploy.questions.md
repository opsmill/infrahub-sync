# Open questions: deploy group (rewrite)

Each bullet is a fact that no source gave. The page that needs it holds a TODO comment.

- Container image: when does the Infrahub adapter move from the image to `opsmill/infrahub-sync-adapters`? Source: the old `container-image.mdx` ("when that happens is not known"). Page: `deploy/install/container-image.mdx`.
- Container image and Kubernetes: does the Helm chart start each command with `/usr/bin/tini -g --`? Source: the comment in `development/Dockerfile` lines 189-193; the chart (opsmill/infrahub-helm#129, open) is not published.
- Trust a private certificate authority: do the IP Fabric and Slurp'it adapters read the certificate? They use the Python libraries of their vendors. Source: plan.txt line 2913 and the old page.
- Trust a private certificate authority: does the worker trust the private certificate authority for destinations other than Infrahub, and does the list of adapters change? Source: plan.txt line 2914 (the roadmap discussion of 8 December 2026).
- Trust a private certificate authority: the Kubernetes values (`caCertificates.certificates`, `caCertificates.existingConfigMap`) and the upgrade behavior wait for the published Helm chart. Source: the old page and plan.txt line 2859.
- Supported platforms and limits: which Infrahub version was tested last, 1.10.6 or 1.11.9? Sources: `platforms-and-limits.mdx` (1.10.6), `deploy/install/configure.mdx` line 639 (1.11.9), the TODO in `integrations/infrahub.mdx` line 30.
- Supported platforms and limits: which destinations and versions will be tested when Infrahub Sync writes to systems other than Infrahub? Source: plan.txt line 2971.
- Supported platforms and limits: can a sync remove the relationship to a single peer, such as the rack of a device? The old page said no; another page said the plan records the removal and applying removes the peer. Source: TODO in `mapping/map-data.mdx` line 135.
- Supported platforms and limits: what is the limit on the size of a sync (about 88,000 records stopped), and do the 64 MiB and 16 MiB limits (INFP-776) change before 3.0? Source: plan.txt line 2954 and the TODO in `guides/best-practices.mdx` line 43.
- Supported platforms and limits: `get-started/demo.mdx` line 208 says that the Kubernetes installation has no web interface yet and links to the section "What a Kubernetes deployment does not do", which no longer says so. The image serves the web interface at the root (`development/Dockerfile`, `INFRAHUB_SYNC_WEB_DIRECTORY`). Who corrects the sentence in `demo.mdx`?
- Move from V2 to V3: do users convert their projects themselves, or does Infrahub Sync convert them automatically and show a message? Source: plan.txt line 3226 (the check-in of 1 December 2026).
- Move from V2 to V3: the web interface warns about the move, and the documentation does not say so yet. Source: plan.txt line 3227.
- Move from V2 to V3: can V2 projects that write to Peering Manager be converted once Infrahub Sync writes to more destinations? Source: plan.txt line 3224. Today the conversion works when the active version of the `peeringmanager` adapter declares the role `destination`.
- Move from V2 to V3: which release does the page first ship with, 3.0 or 3.1? Source: plan.txt line 3228.
- Move from V2 to V3: the section "Wrapper equivalents" is about an earlier alpha and stays only because `automate/ai-agent.mdx` line 31 and `get-started/install.mdx` line 254 link to its anchor. Remove the section and the two links together?
- Manage accounts: do the defaults (5 failed sign-ins, a refusal of 15 minutes, an idle session of 8 hours) suit customer security policies? Source: plan.txt line 3285 (roadmap, INFP-779).
- Troubleshoot a deployment: what is the action for a worker on a different container network on a Docker Compose installation? The tutorial gives only the development stack command. Source: `tutorials/netbox-demo-to-infrahub.mdx` lines 503-512.
- Troubleshoot a deployment: the Kubernetes section waits for the published Helm chart. Source: plan.txt line 3426.
