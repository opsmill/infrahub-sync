# Questions: Trust a private certificate authority

- Slurp'it and IP Fabric: the libraries read the trust variables (httpx 0.28.1 `_config.py` line 34; niquests 3.21.3 `sessions.py` line 1757), but no run against a server with a private certificate authority was made. Who can test: the maintainers of the adapters.
- IP Fabric with `verify_ssl: false`: the SDK sets the check on the session, so niquests may replace it with `REQUESTS_CA_BUNDLE` and turn the check on. Not tested. The maintainers of the adapter can confirm.
- IP Fabric certificate failures: `failure_cause.py` classifies `requests` and `httpx` errors only; a `niquests` certificate error may not give `tls_certificate_rejected`. Not checked. The maintainers of Infrahub Sync can confirm.
- Kubernetes tab: matches infrahub-helm#129 (open); re-check when the chart is published.
- Not tested here: `docker compose up -d --wait` after naming the directory (follows Compose behavior and configure.mdx line 949; no Docker run).
