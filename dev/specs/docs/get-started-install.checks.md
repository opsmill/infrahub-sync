# Checks: Install Infrahub Sync (second round)

Page: `docs/docs/get-started/install.mdx`. Scope: every sentence that this round wrote or rewrote (24 sentences). Sentences carried over from the first round were read for facts and are in the facts list below.

## Subject walk (24 sentences)

| # | Subject | Verb | Can the subject do it? |
| --- | --- | --- | --- |
| 1 | you | install, sign in | yes |
| 2 | the service | has | yes, a property |
| 3 | (imperative, reader) | follow | yes; replaced "Run your first sync registers the first", where a page was the subject |
| 4 | (imperative, reader) | follow | yes; replaced "The next section starts...", where a section was the subject |
| 5 | PostgreSQL and the object store | hold | yes |
| 6 | the API and the worker | exchange | yes |
| 7 | the worker | needs | yes, a property of the deployment |
| 8 | you | lose | yes; replaced "replacing the worker loses nothing" (a gerund as subject) |
| 9 | the worker | keeps | yes |
| 10 | removing the volume | deletes | yes, an action with an effect |
| 11 | `status` | must be | yes, a required state |
| 12 | the Sync API | answers | yes; replaced "the request answers" |
| 13 | `status` | can read | yes |
| 14 | a `dependencies` entry, `workers.live_workers` | identifies | yes, a field names what it records |
| 15 | (imperative) | open | yes; replaced "The same address serves the web interface" |
| 16 | the Sync API | is under `/api` | yes |
| 17 | it (the Sync API or the worker) | stops, logs | yes; replaced "it stops with a line" |
| 18 | the deployment | does not serve | yes |
| 19 | the Secret | needs | yes, a requirement |
| 20 | the pod | does not start | yes; replaced "a key stops the pod" |
| 21 | the events of the pod | name | yes |
| 22 | the Ingress or the Gateway | terminates | yes; replaced "TLS ends" |
| 23 | the CLI | has, refuses | yes |
| 24 | `read -rs` | waits, prints nothing, writes nothing | yes |

Rewritten after the walk: 9 sentences (3, 4, 8, 12, 15, 17, 20, 22, plus 14 reworded from "names").

## Verb walk (22 verbs)

| Verb or expression | Test | Result |
| --- | --- | --- |
| passes (run state passes between) | figurative movement | replaced by "exchange" |
| finds them ready (a restart) | a restart cannot find | replaced by "it has them after a restart" |
| loses nothing (replacing) | gerund subject | replaced |
| serves (the same address) | an address does not serve | replaced |
| ends (TLS ends) | figurative | replaced by "terminates" |
| names (an entry names the cause) | metaphor | replaced by "identifies" |
| stops (a key stops a pod) | a key cannot stop a pod | replaced |
| registers | product verb of the Sync API | kept |
| refuses (the chart refuses to render) | wording of the chart's own error | kept |
| exchange | literal | kept |
| hold | literal | kept |
| keeps | literal | kept |
| deletes | literal | kept |
| answers | HTTP term | kept |
| reads (each container reads keys) | literal | kept |
| creates | literal | kept |
| binds | network term | kept |
| publishes (a port) | Docker term | kept |
| terminates (TLS) | network term | kept |
| waits | literal | kept |
| paste | literal | kept |
| overrides (`--api-url`) | literal | kept |

Replaced: 7 of 22. Naturalness read: the page was read through once from the opening to Next steps; no two sections open with the same construction, and the tab sections are imperative because they are procedures.

## Facts checked against the code (file and line)

- Compose 2.24 or later, three required variables, port 8001 on `127.0.0.1`, profile `cli`: `docker-compose.yml:4, 289, 306, 310, 334, 453`.
- Service names in the table: `docker-compose.yml` services at 89, 106, 131, 151, 184, 241, 260, 346, 451.
- Volume `sync-worker-adapters`: `docker-compose.yml:404, 523`.
- Silo image, AGPLv3, source: `docker-compose.yml:134, 152-153`.
- `/api/health` returns 503 when unhealthy, report in the body: `service/app.py:748-753`; minimum workers default 1: `service/settings.py:105`; status rule: `service/health.py:250-258`.
- `refusing to start:` lines: `service/start_check.py:40, 73, 78`.
- `/api/version` is unauthenticated; the CLI checks `v3-unstable` before an authenticated request: `client/client.py:407-418, 2097-2103`.
- `whoami` fields: `cli.py:2541-2544`. `login --name`: `uv run infrahub-sync login --help`. `configs validate`: `cli.py:979`.
- Configuration by identifier, then name; several matches refused: `cli.py:663-691`.
- Python 3.11 to 3.13: `pyproject.toml:8`. The CLI depends on `infrahub-sdk`, not on `infrahubctl`: `pyproject.toml:17, 129-132`.
- Kubernetes: Helm 4.2.4, Kubernetes 1.36 and 1.37: `dev/specs/018-helm-chart-kubernetes/verification.md:10-12`, `opsmill-implement-report.md:78`. `--wait` alone does not wait for a Job: `dev/adr/0045-...md:93`, `verification.md:112`. Credentials values and `existingSecret`: chart `values.yaml:25-38`. Service type and port: `values.yaml:192-194`. Port forward and in-cluster commands: chart `templates/NOTES.txt:8-28`. Ingress and Gateway values: `values.yaml:316-364`.
- Corrected in this round: the first round told the reader that a Compose `.env` creates the Kubernetes Secret as it is. The `.env` of this page sets three required values and Compose supplies the rest; the chart has no default credential (`values.yaml:25-38`), so the page now points to the `.env` script that sets every key.
- Corrected in this round: "Connect the CLI" said that the token does not appear in the shell history while the example typed it into an `export` line. The example now uses `read -rs`.

## Corrections ledger

No user corrections in this round. Corrections from the first round, kept: no first-start time table; no wrapper script; no "until 3.0.0" note; `.env` script only on this page and `configure.mdx` (required by `tests/compose/test_documentation.py`).

## Mechanical checks

`uv run rumdl check`: no issues. Vale: 0 errors, 3 warnings (sentence case on headings that hold the acronyms CLI and API). Word check for simple, easy, just: no matches. `tests/compose/test_documentation.py`: 220 passed.
