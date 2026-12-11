# Timing of a large-group plan and apply on a local Infrahub, before and after the large-group commits

Measured on 2026-12-11. A plan of 11,000 devices and one group of 11,000 members, and the apply of
the group update it proposes, take a median of 18.1 s with the large-group commits, against
146.6 s without them. The group update alone drops from 126.5 s and 11,001 requests to 5.3 s and
5 requests. Peak server memory during the read and the apply did not change measurably. These figures come from one machine,
with Infrahub on the same host and no source system, so they do not include network delay.

## What was measured

- **Before**: `a7a72d03e`, the `feature/v3-develop` commit before the large-group commits.
- **After**: `aa1d489c7`, branch `038-infrahub-incremental-read`, which holds the four large-group
  commits (peer reads in pages of ids, batched peer resolution, the delta write of a large
  relationship, the last-change read after the comparison) and spec 038. Spec 038 changes
  nothing here: every read is full.
- **Infrahub**: 1.12.5, the development stack of this repository (`development/docker-compose.yml`,
  profile `infrahub`), on fresh data, on a MacBook (Docker Desktop).
- **Data** (`seed.py seed`): 20 `TestBenchSite`, 11,100 `TestBenchDevice` (name, description,
  site), and one `CoreStandardGroup` holding 11,000 of the devices. The group's `members` peer is
  the generic `CoreNode`.
- **Each run** (`bench.py`, in a fresh process with `PYTHONPATH` set to the code measured):
  1. a plan through `Potenda`, reading every kind in full, with `metadata_read` true (Infrahub
     1.12.5 records last changes). The source proposes new descriptions for 10 devices and the
     group's members with 100 swapped;
  2. the comparison and the saving of the plan;
  3. the apply of the group update from the saved plan, by a new destination adapter, as an
     apply does;
  4. a check that the group holds exactly the planned members. It held them in every run.
- **SDK settings**, the same for both: pages of 500 nodes, 5 requests at a time, and a timeout
  of 60 s per request, which both versions set themselves. No request came near it.
- **Runs**: one trial run of each version first (not counted), then 3 runs of each,
  alternating (`series.py`). The 100 swapped members go back and forth, so each run starts from
  an equivalent state. Requests and bytes are counted at the HTTP layer (`httpx.Client.send`).

## Results

Median of 3 runs, with the range.

| Step | Before | After |
|---|---|---|
| Read (sites, devices, group) | 19.2 s (18.4–19.4), 30 requests, 25.3 MB received | 6.3 s (5.9–6.5), 30 requests, 6.8 MB received |
| Comparison and saving the plan | 0.7 s, no request | 6.6 s (5.9–6.9), 2 requests, 7.8 MB received |
| Apply of the group update (100 members swapped) | 126.5 s (123.4–127.5), 11,001 requests, 11.0 MB sent, 5.5 MB received | 5.3 s (5.2–5.6), 5 requests, 0.02 MB sent, 2.1 MB received |
| **Total** | **146.6 s (142.5–147.4)** | **18.1 s (17.4–18.7)** |
| Peak memory during the read and the apply, Infrahub server / database | 2.8 GB / 2.6 GB | 2.8–3.0 GB / 2.6 GB |

## What the results show

- **The apply** gains the most. Before, it resolved each of the 11,000 planned members with one
  request and sent the whole member list back. After, it reads the group's current members once,
  resolves only the 100 new ones in a batch, and writes the 100 removed and 100 added members as a
  delta.
- **The read** receives 73 % fewer bytes and is 3 times faster. Before, it read who last changed
  every value of every node. After, the full read asks for that only for built-in kinds.
- **The comparison and saving step** is slower after: 6.6 s and 7.8 MB, which is when the
  last-change read now runs. For the group, it reads the last change of the `members` field, which
  covers all 11,000 edges and not only the 200 that change. This is the next place to reduce.
- **Server memory**: the samples (`docker stats`, once a second) show the resident memory of
  long-running containers during the read and during the apply. They show no difference between
  the two versions at this size. The counted runs did not keep the samples of the comparison and
  saving step, where the last-change read now runs; `bench.py` now records them
  (`compare_and_save_memory_mib`). The samples do not measure the memory that one request uses.

## What this does not cover

- Network delay between the sync and Infrahub. Against a remote Infrahub, 11,001 requests cost
  more than here, so the gain of the apply would be larger.
- The `main` branch (v2), pull requests #472, #482 and #483, and Microsoft Graph. They were not
  measured here.
- Groups of 26,000 members, several large groups in one plan, and an Infrahub server limited in
  memory.
- Reading only changed nodes (spec 038): it is off, as on every plan today.

## Repeating it

```bash
# Local development Infrahub 1.12.5, on fresh data.
VERSION=1.12.5 docker compose -f development/docker-compose.yml --profile infrahub up --detach --wait
export INFRAHUB_API_TOKEN=<development token>
uv run --no-sync python dev/specs/038-infrahub-incremental-read/timing/seed.py http://127.0.0.1:8000 seed
# Extract both versions of `infrahub_sync` (git archive), then edit the paths at the top of
# series.py and bench.py (`ROOT`, `PYTHON`, the run folder) and run. Both scripts ignore
# INFRAHUB_ADDRESS and INFRAHUB_URL, so only the address given here is read and written:
python dev/specs/038-infrahub-incremental-read/timing/series.py http://127.0.0.1:8000
```

`results.jsonl` holds the six counted runs.
