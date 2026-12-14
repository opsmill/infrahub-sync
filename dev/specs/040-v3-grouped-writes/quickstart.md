# Acceptance guide: grouped, parallel writes of the V3 apply

## Prerequisites

- `uv sync --extra dev --extra prefect --extra service`, then `uv run --no-sync ...`.
- For the live checks and the benchmark: Docker, the development stack (`uv run invoke dev.start`), and the
  NetBox tier M dump of the benchmark. Check which checkout started a running stack first
  (`docker ps --format '{{.Names}} {{.Label "com.docker.compose.project.working_dir"}}'`).

## 1. Offline checks

```bash
uv run --no-sync pytest tests/potenda/test_grouped_apply.py tests/adapters/test_infrahub_grouped_writes.py \
  tests/service/test_resume_view.py tests/configuration/test_infrahub_write_settings.py
uv run --no-sync invoke tests.tests-unit      # at the checkpoint
```

Expected:

- groups close at the size, tier and peer rules, and none is sent past the distance limit;
- `committed` is reported in stored order;
- a refused alias, a transport failure and a lost lock give the record of
  [contracts/apply-record.md](contracts/apply-record.md), and the other aliases of a partly refused group that
  answered with an id are applied;
- on an interrupt, no worker thread sends a request after the stop signal, and the original error is
  re-raised only after the running groups returned;
- a shed HTTP 429 is sent again within the bound, and a 429 without the shed header is not;
- a resume sends an existing create as `Update` when the node holds the run's source, and refuses it
  otherwise;
- with both settings at 1, one request per operation.

## 2. Live checks (research R1)

```bash
uv run --no-sync pytest -m integration tests/integration/test_infrahub_grouped_write_integration.py \
  tests/integration/test_infrahub_replace_set_shrink_integration.py \
  tests/integration/test_infrahub_keyed_write_integration.py
VERSION=1.12.5 uv run --no-sync invoke dev.start --preset infrahub   # then the same tests
```

Record in research.md R1: whether `Update` replaces and empties a peer list, the stale-id answer, whether
the other mutations of a partly refused request were kept and their ids sent in `data`, and the count of
transient database errors of 5 groups of creates sent at the same time.

## 3. Benchmark, tier M (success criteria SC-001 to SC-006 and SC-008)

Before any code change, measure the baseline at the base commit (T001): in a temporary worktree at
`d014c3420` whose only change is the adapter install step of `tasks/bench.py`, run the `cold` and `changed`
scenarios three times each without the write options, and store the records as
`measurements/baseline-d014c3420.json` with the diff of the install step.

```bash
W="--write-batch-size 20 --write-concurrency 5"
uv run --no-sync invoke bench.run --line v3 --tier M --scenario cold --repetitions 3 $W
uv run --no-sync invoke bench.run --line v3 --tier M --scenario changed --repetitions 3 $W
uv run --no-sync invoke bench.run --line v3 --tier M --scenario warm --repetitions 3 $W
```

- While the `cold` apply runs: `docker stats --no-stream` every 2 seconds, kept for the apply window; count
  the HTTP 429 answers in the Infrahub server's log.
- Compare each record with [measurements/baseline-tier-m.json](measurements/baseline-tier-m.json): median
  `apply_seconds` (SC-001, SC-002), `operations_digest`, `problems`, `left_out`, `kept` (SC-003),
  `infrahub_counts` and the following warm plan (SC-004).
- SC-005 and SC-008: three `cold` and three `changed` repetitions with `--write-batch-size 1
  --write-concurrency 1`; count the mutation requests of one `cold` repetition, and compare the median apply
  times with the baseline.
- Profile of the `changed` apply (SC-002): one repetition before and one after, with py-spy as in
  [measurements/v3-apply-profile.md](measurements/v3-apply-profile.md), "Method".
- Store the records and a short report in `measurements/` of this spec.

## 4. Resume (SC-007)

Stop the worker container in the middle of a grouped `cold` apply (`docker kill` of the worker), then:

```bash
uv run --no-sync infrahub-sync verify <run-id>
uv run --no-sync infrahub-sync runs resume <run-id> --expected-checksum <checksum>
```

Expected: the run ends `applied`; `infrahub_counts` equal the baseline's; each resumed node holds the plan's
values and peers; a following sync plans nothing.
