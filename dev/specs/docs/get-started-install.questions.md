# Open questions: Install Infrahub Sync

1. Length. The plan (line 830) sets 100 to 140 lines for this page. The page has about 370 lines because the Kubernetes procedure is on it: no other page holds a `helm install` procedure (`deploy/install/overview.mdx` describes what a release contains). Who can decide: the documentation owner. Options: move the Kubernetes tab to its own page under "Install & configure", or keep it here.
2. Chart publication. The note that the chart is not in the registry is carried from the earlier page and from `deploy/install/configure.mdx`. Nothing in this repository says whether the chart is published. Who can supply it: the chart owner.
3. Ingress and Gateway API routes. Whether either route was tested on a cluster is not stated in spec 018 or in the chart checkout (inline TODO on the page). Who can supply it: the chart owner.
4. Teardown. The model page of the plan ends with stop and remove. This page has no stop or remove procedure for Compose. Which page holds it is not known to this page owner; `deploy/maintain/` may. Who can supply it: the documentation owner.
5. Python versions for the CLI. Answered from `pyproject.toml:8` (3.11 to 3.13); the earlier contradiction with "3.10" does not remain on this page. Other pages may still say 3.10 (plan line 838).
