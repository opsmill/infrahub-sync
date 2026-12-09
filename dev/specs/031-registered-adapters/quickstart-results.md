# Results of the first end-to-end run of registered adapters

Status: complete. The run ended on 2026-11-25 at about 23:20 UTC.

Base commit: `1ca17fd8` of branch `031-registered-adapters`.

This file records what was observed when the image was built with the adapter
projects and the stack was started with real containers. Each section ends
with a result line. "Not verified" marks anything that could not be checked.

## How the run was set up

- Host: macOS on Apple silicon, Docker 29.8.2 (`arm64`). The image was built for `linux/arm64`.
- Another development stack (Compose project `infrahub-sync-dev`) and a local NetBox (project
  `infrahub-sync-netbox`) were running on the computer. They were not stopped or changed.
- Every container, volume and network of this run belongs to a Compose project whose name starts
  with `e2e031`. The image tag is `infrahub-sync:e2e031`.
- The `invoke dev.*` tasks were not used, because they resolve the default project and the default
  ports of the other stack. The stack was started with `docker compose` directly:

    ```bash
    docker compose -p e2e031dev --env-file <scratch>/dev.env \
      -f development/docker-compose.yml -f <scratch>/dev.override.yml \
      --profile sync --profile infrahub up -d --no-build --wait
    ```

- `<scratch>/dev.env` sets `SYNC_IMAGE=infrahub-sync:e2e031` and the port variables that the Compose
  file offers: `SYNC_API_PORT=18001`, `PREFECT_PORT=14230`, `MINIO_PORT=19010`,
  `STORAGE_POSTGRES_PORT=15440`, `INFRAHUB_PORT=18000`.
- `<scratch>/dev.override.yml` is outside the repository. It sets
  `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS=true` on `sync-api` and mounts a directory with one records
  file, read-only, at `/srv/e2e031-records` in `sync-worker`.
- The CLI ran on the host with `INFRAHUB_SYNC_API_URL=http://127.0.0.1:18001` and
  `INFRAHUB_SYNC_API_TOKEN=<development admin token>`.
- The destination is the Infrahub of the `e2e031dev` project (`http://127.0.0.1:18000` from the host,
  `http://infrahub-server:8000` from the worker), with the schema snapshot `tests/data/nightly_schema`
  loaded and the branch `netbox-import` created.
- The NetBox source is the local NetBox that was already running (NetBox 4.7.1, 72 devices, 24 sites).
  The worker read it at `http://host.docker.internal:8082`. A plan only reads the source. Which
  dataset that NetBox holds was not verified; its counts are those of the `demo` dataset plus one tag
  (see section E).
- The stored credentials `netbox-token` and `infrahub-token` were created through the Sync API with
  the development values of the repository.

## A. Build the image

Command:

```bash
git submodule update --init frontend/vendor/infrahub
docker build --progress=plain -t infrahub-sync:e2e031 \
  --build-arg VERSION=e2e031 --build-arg REVISION=1ca17fd8 -f Dockerfile .
```

Observed:

- The submodule `frontend/vendor/infrahub` was fetched at `2577dc18`. The real `web` stage was built
  (`pnpm install --frozen-lockfile` and `vite build` ran; `/opt/infrahub-sync/web` holds `index.html`
  and 21 files under `assets/`). No stub was used.
- The adapter stage (`[build 11/11]`, `python -P -m infrahub_sync.adapter_files.image`) took 83.7
  seconds and built eight files. The layer was not cached. Whether the uv cache mount was warm is not
  known. The stage needs the network: it fetched the wheels of `ipfabricsync` and `msgraphsync`.
- `/opt/infrahub-sync/adapters` is 36,972 KiB (`du -sk`), almost all of it two files:

    | File | Bytes | Members | Compiled libraries (`.so`) |
    | --- | --- | --- | --- |
    | `aci-1.0.0.dev0+gcce0bd17-py3-any.adapter.zip` | 6,962 | 6 | 0 |
    | `genericrestapi-1.0.0.dev0+gaf253d20-py3-any.adapter.zip` | 4,769 | 6 | 0 |
    | `ipfabricsync-1.0.0.dev0+gf60a6d96-cp313-linux_aarch64.adapter.zip` | 4,486,842 | 511 | 3 |
    | `msgraphsync-1.0.0.dev0+g17fdc804-cp313-linux_aarch64.adapter.zip` | 33,235,761 | 17,511 | 9 |
    | `nautobot-1.0.0.dev0+g48101562-py3-any.adapter.zip` | 5,551 | 6 | 0 |
    | `netbox-1.0.0.dev0+g5c67bcf5-py3-any.adapter.zip` | 4,612 | 6 | 0 |
    | `prometheus-1.0.0.dev0+g77c90fac-py3-any.adapter.zip` | 7,479 | 6 | 0 |
    | `slurpitsync-1.0.0.dev0+g929a55a2-py3-any.adapter.zip` | 88,450 | 65 | 0 |

- `image_adapters.json` inside the installed package
  (`/opt/infrahub-sync/venv/lib/python3.13/site-packages/infrahub_sync/image_adapters.json`) lists the
  eight files, each with its name, version and SHA-256. The checksums are the ones the build printed.
- Ownership and modes: the directory is `root:root 0755`, each file is `root:root 0444`, the list is
  `root:root 0644`. The runtime user is `10001:10001`, and `touch /opt/infrahub-sync/adapters/x` as
  that user answers `Permission denied`.
- The image is 991,592,532 bytes and holds 124 installed distributions.
- The vendor clients are still dependencies of the Sync package at this commit, so the image holds
  `pynetbox` 7.9.0, `pynautobot` 2.7.2 and `prometheus-client` 0.26.0. It does not hold `ipfabric`,
  `slurpit-sdk`, `msgraph-sdk`, `azure-identity`, `niquests` or `urllib3-future`: those are only inside
  the adapter files.
- **The NetBox, Nautobot and Prometheus files carry no vendor client.** Each holds 6 members: the
  adapter package, its metadata and the declaration. The build leaves `pynetbox` out because the Sync
  package provides it today. See section E for what this means for the removal.
- By reading only, not observed in a build: `.dockerignore` admits `adapters` whole, so a local
  `adapters/<name>/.venv` would enter the build context. This worktree had none.

Result: pass.

## B. Start the stack on an empty database and bucket (before the fix of section C)

The development stack was started as described above, from the image of section A and the source of
commit `1ca17fd8`.

Observed in the worker container (`mount`, `id`):

- The root file system is a writable overlay. The Sync services of the development Compose file have
  no `read_only` and no `tmpfs`. Only the root `docker-compose.yml` has the hardened shape.
- `infrahub_sync` of the checkout is mounted read-only over the installed package, so
  `image_adapters.json` in the container is the committed, empty list, while
  `/opt/infrahub-sync/adapters` holds the eight files.

Bootstrap log, one line for each of the eight files:

```text
INFO | infrahub_sync.service.adapter_bootstrap - adapter file of the image skipped: its checksum is not listed file=netbox-1.0.0.dev0+g5c67bcf5-py3-any.adapter.zip sha256=d8a98cb8...
```

Bootstrap completed with exit code 0, and the Sync API and the worker became healthy.

```bash
infrahub-sync adapters list          # prints nothing, exit code 0
infrahub-sync adapters list --json   # {"items": [], "next_cursor": null}
```

`adapters list` prints no line at all for an empty registry, not even a header or "no adapter".

Result: fail for quickstart scenario 1, step 2 (expected one version for each adapter, origin
`image`; observed none). This is the known defect of the development stack. It is fixed in section C.
The same steps on the root `docker-compose.yml` are in section B2.

## C. Fix of the development stack

Defect: `development/docker-compose.yml` mounts the checkout's `infrahub_sync` over the installed
package, so bootstrap reads the committed, empty `image_adapters.json` and registers no adapter file
of the image (section B).

Fix, commit `d6b10c12`:

- The image build also copies the list that it wrote into the package to
  `/opt/infrahub-sync/image_adapters.json` (`root:root 0444`). The path is outside the package and
  outside `/opt/infrahub-sync/adapters`, so a directory mounted over the adapter files cannot bring a
  list with it.
- Bootstrap reads that copy only when `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is on. Only the
  `sync-bootstrap` service of `development/docker-compose.yml` sets it. It is a flag with a fixed
  path, not a path setting. One warning line says when it is on.
- Without the variable, bootstrap reads the list of the Sync package, as before. FR-032a holds
  unchanged for the release image and the root `docker-compose.yml` (verified in section B2). A test
  asserts that the root Compose file does not set the variable.
- With the variable on and an image that holds no copy of the list, bootstrap fails with
  `image-adapters-not-registered: FileNotFoundError`. This case was tested in a unit test only.

Related fixes:

- Commit `0d991442`: the build-inputs hash of `tasks/dev.py` now covers `adapters/`
  (`BUILD_INPUT_ADAPTER_PATHS`), so `dev.start` rebuilds the image when an adapter project changes.
  `.dockerignore` now leaves out `.venv`, `.pytest_cache` and `.ruff_cache`, and the hash skips the
  same directories. The `dev.*` tasks themselves were not run (see "How the run was set up").
- Commit `3b4ddd44`: `READ_ONLY_ROOTS` of `tests/image/conftest.py` includes
  `/opt/infrahub-sync/adapters`. The `docker` test that uses it was not run; the same fact was checked
  by hand in sections A and B2.

Observed after the rebuild (the adapter stage took 33.2 seconds with a warm uv cache, and gave the same
eight checksums as the first build), on an empty database and an empty bucket:

```text
WARNING | infrahub_sync.service.adapter_bootstrap - development setting: the list of the adapter files is read from the image, not from the Sync package variable=INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST path=/opt/infrahub-sync/image_adapters.json listed=8
INFO    | infrahub_sync.service.adapter_bootstrap - adapter file of the image registered adapter=aci version=1.0.0.dev0+gcce0bd17 sha256=87442d38... signature_state=image
(one such line for each of the eight adapters)
```

```text
$ infrahub-sync adapters list
aci             1.0.0.dev0+gcce0bd17  registered  image  image  py3-any              supported
genericrestapi  1.0.0.dev0+gaf253d20  registered  image  image  py3-any              supported
ipfabricsync    1.0.0.dev0+gf60a6d96  registered  image  image  cp313-linux_aarch64  supported
msgraphsync     1.0.0.dev0+g17fdc804  registered  image  image  cp313-linux_aarch64  supported
nautobot        1.0.0.dev0+g48101562  registered  image  image  py3-any              supported
netbox          1.0.0.dev0+g5c67bcf5  registered  image  image  py3-any              supported
prometheus      1.0.0.dev0+g77c90fac  registered  image  image  py3-any              supported
slurpitsync     1.0.0.dev0+g929a55a2  registered  image  image  py3-any              supported
```

Eight adapters, not the ten of quickstart scenario 1: `peeringmanager` and `webex` have no project at
this commit.

Not covered by the fix: the mode of `dev.deps` where the Sync API, the worker and bootstrap run on
the host. There `/opt/infrahub-sync/adapters` does not exist, so bootstrap registers nothing. Not
verified in a run.

Result: pass. The defect is fixed.

## D. A plan through a registered adapter (development stack)

Steps:

```bash
infrahub-sync adapters build tests/fixtures/adapter_projects/sample/1.0.0 --output <scratch>/sample-out
infrahub-sync adapters register <scratch>/sample-out/sample-1.0.0-py3-any.adapter.zip
infrahub-sync configs register <scratch>/sample.e2e031.yml --reason "..."
infrahubctl branch create e2e031-sample
infrahub-sync plan --config-id <config-id> --version 1 --branch e2e031-sample --reason "..."
```

- The records file holds two records under the key `tags`. It is in a directory of the host that the
  override file mounts read-only at `/srv/e2e031-records` in `sync-worker`. The configuration sets
  `records_path: /srv/e2e031-records/records.json`, maps `tags` to `BuiltinTag`, and names the
  Infrahub of the stack as the destination with the stored credential `infrahub-token`.
- `adapters register` answered `signature_state: none`; `adapters list --name sample` prints
  `sample 1.0.0 registered none api py3-any supported`.
- `configs register` answered `adapter: sample 1.0.0` and `validated_with: sample 1.0.0`.

Observed for the plan `20261125T2310-5aa83b8a`:

```text
operations: 2
by_action: create=2
by_kind: BuiltinTag=2
```

`infrahub-sync runs show`:

```text
phase: planned
outcome: planned
adapter: sample 1.0.0 sha256=982d07937a201e622e69cb2a430d47705a8d3f8c47aa52c2974620d216510f9c
source_read: state=succeeded mode=full ... nodes=BuiltinTag:2
```

Log of the child process of the Prefect worker:

```text
Flow run 'Plan sync of e2e031-sample' - infrahub_sync.adapter_files.loading | adapter file read from the object store adapter=sample adapter_version=1.0.0
Flow run 'Plan sync of e2e031-sample' - infrahub_sync.adapter_files.loading | adapter loaded for the run run_id=20261125T2310-5aa83b8a adapter=sample adapter_version=1.0.0 size_bytes=3131 check_seconds=0.014 read_seconds=0.012 unpack_seconds=0.017 import_seconds=0.012 load_seconds=0.056
```

Row of `run_adapter_uses`:

```text
20261125T2310-5aa83b8a|source|sample|1.0.0|982d0793...10f9c|2026-11-25T23:10:44.286619+00:00
```

After the run, the worker cache `/var/lib/infrahub-sync/adapters` holds `982d0793...10f9c.zip` (3,131
bytes), and no directory `infrahub-sync-adapter-*` is left under `/tmp/infrahub-sync`.

So the file was downloaded from the object store, its checksum was verified, it was unpacked, the two
classes were imported from it, the source was read with them, and the run recorded the name, the
version and the checksum.

The same plan on the hardened stack (read-only root, tmpfs, user 10001) is in section B2.

Result: pass.

## E. NetBox: the fallback, and the registered file

The same package was planned twice: `examples/netbox_to_infrahub/package.yml` with only its two `url`
settings changed, against the same NetBox and an empty branch `netbox-import` of the same Infrahub. A
plan writes nothing, so the branch was empty both times.

| | Before the fix: no adapter version registered | After the fix: bootstrap registered `netbox` |
| --- | --- | --- |
| `configs register` | `adapter: <none>`, `validated_with: <none>` | `adapter: netbox 1.0.0.dev0+g5c67bcf5`, `validated_with:` the same |
| Run | `20261125T1921-c6e5579d` | `20261125T1930-f3efb23a` |
| Adapter code that read NetBox | the module of the package (the fallback) | the registered file |
| `runs show`, line `adapter:` | no such line | `adapter: netbox 1.0.0.dev0+g5c67bcf5 sha256=d8a98cb8...70319` |
| Row in `run_adapter_uses` | none (the table had 0 rows) | one row with the same name, version and checksum |
| Outcome | `planned` | `planned` |
| Operations | 1,688, all creates | 1,688, all creates |
| Operations of each kind | see below | identical |
| Source read state | `succeeded`, mode `full` | `succeeded`, mode `full` |

Operations of each kind, both runs: `BuiltinTag=27, DcimCircuit=29, DcimDevice=44, DcimDeviceType=14,
DcimPlatform=3, InterfaceLag=26, InterfacePhysical=1119, IpamAggregate=4, IpamIPAddress=180,
IpamNamespace=6, IpamPrefix=90, IpamRouteTarget=12, IpamVLAN=24, IpamVLANGroup=7, IpamVRF=6,
LocationRack=42, LocationSite=24, OrganizationManufacturer=14, OrganizationProvider=9,
OrganizationRIR=8`.

Loading line of the second run:

```text
adapter file read from the object store adapter=netbox adapter_version=1.0.0.dev0+g5c67bcf5
adapter loaded for the run run_id=20261125T1930-f3efb23a adapter=netbox ... size_bytes=4612 check_seconds=0.012 read_seconds=0.005 unpack_seconds=0.002 import_seconds=0.011 load_seconds=0.029
```

What this shows:

- **Once bootstrap registers the NetBox file, a NetBox configuration registered afterwards is no
  longer on the fallback.** It records the adapter version at registration, and its plan loads the
  registered file. The plan worked and has the same operations as the plan through the module.
- The fallback itself works in the real stack: with no registered version the plan is built with the
  module of the package and records no adapter.
- The two plan checksums differ (`5489b23f...` and `7d9ef200...`). Whether the checksum covers the
  identity of the run or of the configuration was not verified, so the comparison above is on the
  operation counts and the read counters only, not on each operation.
- The testing guide states 1,687 operations for the pinned `demo` dataset. This NetBox gave 1,688 with
  27 tags. It is a NetBox that other work uses, so its data may differ from the pinned dataset by one
  tag. Not verified further.
- **The registered NetBox file works only because the image still holds `pynetbox`.** The file has 6
  members and no vendor client (section A): the build leaves `pynetbox` out because the Sync package
  provides it. The image holds `pynetbox` 7.9.0, so that is the client the adapter of the file can
  import. This is concluded from the content of the file and of the image; the import itself was not
  traced.
- What proves that the registered file read NetBox in the second run: the loading lines of the run
  in the worker log, the row in `run_adapter_uses`, and the line `adapter:` of `runs show`. The
  `sample` plan of section D goes through the same code, and `sample` has no module in the package,
  so its records can only have been read by the classes of the file. No log line of the NetBox read
  itself was captured that names the module that made it.
- The source read counters of the second run were captured only in part (the line was cut), so the
  full comparison is on the operations of each kind.
- Not observed: a NetBox configuration that was registered before any adapter version existed, and
  then planned after bootstrap registered `netbox`. By the code (`load_registered_adapter`) such a
  configuration is refused until an administrator moves it; quickstart scenario 5, step 5 covers it.

Result: pass.

## B2. The hardened stack: the root `docker-compose.yml`

The root Compose file was started with the same image, under the project `e2e031rel`, on an empty
database and an empty bucket:

```bash
docker compose -p e2e031rel --env-file <scratch>/rel.env \
  -f docker-compose.yml -f <scratch>/rel.override.yml up -d --wait
```

`<scratch>/rel.env` sets `INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync`, `VERSION=e2e031`,
`INFRAHUB_SYNC_API_PORT=18011`, `INFRAHUB_SYNC_PREFECT_PORT=14231` and the required credentials with
values made for this run. The override sets `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS=true` on
`sync-api`, and gives `sync-worker` the records mount and the host name `host.docker.internal`. The
destination is the Infrahub of the `e2e031dev` project, read at `http://host.docker.internal:18000`.

Observed in the worker container:

```text
uid=10001(infrahub-sync) gid=10001(infrahub-sync)
overlay on / type overlay (ro,...)
tmpfs on /tmp/infrahub-sync type tmpfs (rw,nosuid,nodev,noexec,relatime,mode=700,uid=10001,gid=10001)
tmpfs on /var/lib/infrahub-sync type tmpfs (rw,nosuid,nodev,noexec,relatime,mode=700,uid=10001,gid=10001)
touch: cannot touch '/opt/infrahub-sync/adapters/x': Read-only file system
```

- `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is not set in the worker container (`env`), and the root
  Compose file does not name it.
- Bootstrap logged `adapter file of the image registered` for each of the eight files, with no
  development warning. It read the list of the Sync package. `adapters list` prints the same eight
  lines as in section C, each with origin `image`.
- The sample plan of section D was repeated here (run `20261125T2315-30adfdf4`): 2 operations,
  `outcome: planned`, `adapter: sample 1.0.0 sha256=982d0793...10f9c` in `runs show`, one row in
  `run_adapter_uses`, the cached file in `/var/lib/infrahub-sync/adapters` on the tmpfs, and no
  unpacked directory left under `/tmp/infrahub-sync`.
- A restart of the worker container empties the cache: the tmpfs is new, and the directory
  `/var/lib/infrahub-sync/adapters` does not exist until the first load.
- The NetBox plan was not repeated on this stack.
- The outbound network of the stack was not closed, although the quickstart asks for it in scenarios 1
  and 6. Not verified: that a start with no outbound network registers the same files.

Result: pass for quickstart scenario 1, steps 1 and 2, with eight adapters. Step 3 was done on the
development stack (section E). Step 4 is expected to fail at this commit (section A).

## F. Refusals

### A changed byte in the stored object (development stack)

1. One byte in the middle of the stored object of `sample` 1.0.0 was changed through the S3 API (get,
   change, put with the same key and the same length): key
   `infrahub-sync/adapters/sample/1.0.0/982d0793...10f9c/file`, SHA-256 of the content from
   `982d07937a20...` to `b9897927f10b...`. The unconditional put was accepted by the object store.
2. The cached copy of the file was deleted in the worker container, because a worker that holds the
   file in its cache does not read the object store.
3. A plan was started: run `20261125T2313-35f407b3`.

```text
plan failed: AdapterLoadError
failure type: adapter_unavailable (source sample)
cause: The file of the adapter sample 1.0.0 does not have the size and the SHA-256 that its record states
hint: Plan again: the worker reads the object store again. When the plan fails the same way, the file in the object store changed; ask an administrator to move the configuration to another version with `infrahub-sync adapters move sample --to <version>`.
phase: plan-failed
source_read: state=not_started
destination_read: state=not_started
```

Worker log:

```text
RuntimeError: AdapterLoadError: the adapter sample 1.0.0 cannot be loaded for the run: adapter-checksum-mismatch
```

- The source was not read and the destination was not read. `run_adapter_uses` has no row for the run.
- `runs show` prints the sentence of the cause, not the code `adapter-checksum-mismatch`. The code is
  in the worker log. Whether the HTTP body of the run holds the code was not verified.
- After the original bytes were put back, the next plan was built (2 operations).

Result: pass.

### An unsigned file with the default settings (hardened stack)

With `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` not set on `sync-api`:

```text
$ infrahub-sync adapters register sample-1.1.0-py3-any.adapter.zip
status: 422
code: adapter-signature-required
```

`adapters list --all` was the same before and after, and `adapter_versions` held one row for `sample`
(version 1.0.0, registered earlier with the flag on). The bucket was not listed: not verified.

Result: pass. The other steps of quickstart scenario 5 were not run.

### A file with compiled code on the `noexec` mounts (hardened stack)

Configurations that name `ipfabricsync` and `msgraphsync` were registered with a stored credential
whose value is not a real secret, and with a schema mapping that names a kind the destination does
not have. A run therefore stops after the loading step and before it contacts the source.

On the hardened stack, as the repository ships it (runs `20261125T2316-6fe9de14` for `ipfabricsync`,
`20261125T2315-188cdbcb` and `20261125T2316-31eab733` for `msgraphsync`):

```text
plan failed: AdapterLoadError
failure type: adapter_unavailable (source ipfabricsync)
cause: The adapter ipfabricsync 1.0.0.dev0+gf60a6d96 holds compiled code, and the worker unpacks adapter files into a directory on a mount that does not allow loading compiled code (noexec)
hint: Set INFRAHUB_SYNC_ADAPTER_UNPACK_DIR on every worker to a directory on a mount that allows it, then plan again.
source_read: state=not_started
```

Worker log: `... cannot be loaded for the run: adapter-unpack-dir-noexec`.

- **On the root `docker-compose.yml` as shipped, no IP Fabric and no Microsoft Graph plan can be
  built.** Both adapters are registered by bootstrap and listed as `supported`, a configuration that
  names them is accepted and validated, and every plan is refused.
- The file is downloaded, verified, cached and fully unpacked before the refusal: the check on the
  mount comes after the unpack. For `msgraphsync` that is 17,511 members written and removed for each
  refused run (`plan_preparing: stopped after 0.9s`).
- A refused run logs no line with the loading times.

On the development stack, whose Sync services have a writable root and no tmpfs, both files loaded
(section G). The development stack therefore hides this limit.

One experiment outside the repository, to check the remedy that the hint names: an override file of
this run added one more tmpfs to the worker, with the option `exec`, at
`/var/lib/infrahub-sync-unpack`, and set `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` to it. The three shipped
mounts stayed `noexec`. Both files then loaded and their classes were imported (section G), and the
directory was empty after each run. The hardening of the repository was not changed, and the decision
on which mount allows compiled code stays open.

Result: pass for the behavior asked for (the refusal with `adapter-unpack-dir-noexec`). The limit
itself remains and blocks two maintained adapters on the shipped Compose deployment.

## G. Loading time

The times are those of the new log line `adapter loaded for the run` (commit `0c09ef96`), in seconds.
"First" is the first plan after the worker container was created again or restarted, with an empty
cache (the log says `adapter file read from the object store`). "Second" is the next plan of the same
configuration (`adapter file read from the cache of the worker`). Each number is one measurement.

| Stack | Adapter | Plan | check | read | unpack | import | total |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Development (writable overlay) | `sample`, 3 KiB | first | 0.012 | 0.004 | 0.002 | 0.006 | 0.024 |
| Development | `sample` | second | 0.016 | 0.001 | 0.004 | 0.008 | 0.028 |
| Development | `netbox`, 5 KiB | first | 0.012 | 0.005 | 0.002 | 0.011 | 0.029 |
| Development | `ipfabricsync`, 4.3 MiB | first | 0.064 | 0.179 | 0.688 | 1.096 | 2.027 |
| Development | `msgraphsync`, 31.7 MiB | first | 0.034 | 0.160 | 6.146 | 0.347 | **6.687** |
| Development | `msgraphsync` | second | 0.014 | 0.019 | 4.371 | 0.249 | **4.653** |
| Hardened (tmpfs) | `sample` | first | 0.011 | 0.004 | 0.001 | 0.006 | 0.023 |
| Hardened | `sample` | second | 0.011 | 0.001 | 0.002 | 0.005 | 0.019 |
| Hardened, with the experiment mount | `ipfabricsync` | first | 0.014 | 0.014 | 0.055 | 0.397 | 0.480 |
| Hardened, with the experiment mount | `ipfabricsync` | second | 0.014 | 0.003 | 0.048 | 0.384 | 0.449 |
| Hardened, with the experiment mount | `msgraphsync` | first | 0.013 | 0.065 | 1.695 | 0.185 | 1.959 |
| Hardened, with the experiment mount | `msgraphsync` | second | 0.014 | 0.015 | 1.192 | 0.167 | **1.387** |

Against the expected values of quickstart scenario 6 (first under 5 seconds, second under 1 second):

- `sample`, and every file with no carried library: far below both values on both stacks.
- `msgraphsync`, the largest file: on tmpfs the first load meets the value (1.96 s) and the second
  does not (1.39 s). On the writable overlay of the development stack neither does (6.69 s and
  4.65 s).
- The cache of the worker saves only the read from the object store, which is the smallest step
  (0.07 s to 0.16 s for 31.7 MiB). The unpack is repeated for each run and is 85% to 94% of the
  total for `msgraphsync`. A second plan cannot be much faster than a first one as long as each run
  unpacks the file again.
- On the hardened stack as shipped, `msgraphsync` and `ipfabricsync` do not load (section F). The
  refused `msgraphsync` runs show `plan_preparing: stopped after 0.9s`, which includes the download or
  the cache read, the verification and the unpack.
- The loading step logged no time before this run. The log line was added for it.

Result: partial. Pass for `sample`. For the largest file, the second load is over 1 second on every
stack measured, and the first load is over 5 seconds on the development stack. Not fixed: it needs a
decision (for example, keep the unpacked directory between runs of one worker).

## A mistake of this run that touched another stack

While checking the fix of `tasks/dev.py`, the command `uv run pytest tests/dev_stack -q -n auto` was
run twice. The directory holds the smoke suite (`tests/dev_stack/smoke/`). The suite is not left out
by default, and it reads the default addresses of the development stack, so it ran against the other
development stack of this computer (project `infrahub-sync-dev`, ports 8001 and 8000), not against
the stack of this run.

What it left there, read back through the Sync API of that stack:

- 24 audit events between 19:26 and 19:28 UTC on 2026-11-25: 18 `infrahub_sync.config.unavailable`
  (refused registrations) and 6 `infrahub_sync.schedule.refused`.
- No configuration, run or schedule was created: the lists hold 1 configuration, 3 runs and 1
  schedule, none from that time.
- 15 tests failed with `BranchNotFoundError` for the branch `preview-smoke`, which that Infrahub does
  not have. Whether any test wrote to that Infrahub before it failed was not verified; its branch list
  shows `main` only.

Nothing was removed or repaired on that stack. After this, only `tests/dev_stack/test_build_inputs.py`
was run from that directory.

A hazard for later work: `uv run pytest tests/dev_stack` writes to whatever development stack is
running, unless `-m "not smoke"` is given.

### Corrections after a read-only analysis on 2026-11-26

A second agent read the log of the Sync API of that stack, its lists, and the Infrahub instance, with
read requests only. It corrected the record above:

- The command ran three times in that window, not twice: the 24 events are three groups of 8, at
  19:27:18, 19:27:38 and 19:27:46 UTC.
- The stack was reached three more times on 2026-11-25: at 00:20 UTC (8 events), 11:34 UTC (3 events)
  and 14:16 UTC (10 events, two of them from `tests/integration/test_managed_write_guard_live.py`).
  That is 45 events in total. The 14:16 requests came from this worktree. The origin of the 00:20 and
  11:34 requests is not known.
- The Infrahub instance has three branches, all created on 2026-11-23, not `main` only. It recorded no
  event since 2026-11-24, and the tests failed on their first read, before their write requests. So no
  test wrote to it.
- Every write request to the Sync API was refused: 18 `POST /api/configs` with status 400 and
  6 `POST /api/schedules` with status 404. No run was requested.
- Not verified, inferred from the code: one row in the table `mutation_receipts` in the state
  `reserved` for each refused registration, and one hidden audit row for each refused request for a run
  that does not exist.
- The other stack ran the server of release 3.0.0a5, started from the checkout `.worktrees/preview-v3`.

On 2026-11-26 the product owner asked for that stack to be destroyed and built again. `AGENTS.md` now
states that a bare `pytest` command does not exclude the live tests.

## Defects and limits found

| # | What | State |
| --- | --- | --- |
| 1 | The development stack registered no adapter file of the image | Fixed, `d6b10c12` |
| 2 | The development image was not rebuilt when an adapter project changed | Fixed, `0d991442` |
| 3 | `READ_ONLY_ROOTS` did not include the directory of the adapter files | Fixed, `3b4ddd44` |
| 4 | The loading step logged no time | Fixed, `0c09ef96` |
| 5 | On the shipped root Compose file, `ipfabricsync` and `msgraphsync` are registered and accepted, and every plan is refused with `adapter-unpack-dir-noexec` | Open, needs the decision on the mounts |
| 6 | The NetBox, Nautobot and Prometheus adapter files carry no vendor client; they import it from the image | Open, see below |
| 7 | The second load of `msgraphsync` takes more than 1 second, because each run unpacks the file again | Open |
| 8 | The check on the `noexec` mount comes after the whole file is unpacked | Fixed (T105); observed in section J, step 9 |
| 9 | `adapters list` prints nothing at all when no adapter version is registered | Open, small |
| 10 | `runs show` prints the cause of an adapter refusal as a sentence, without its code | Open, small; the HTTP body holds the code (section J, step 2) |
| 11 | With `dev.deps` (Sync on the host), bootstrap has no `/opt/infrahub-sync/adapters` and registers nothing | Open, read from the code only |
| 12 | `uv run pytest tests/dev_stack` runs the smoke suite against a running development stack | Open, see the mistake above |
| 13 | `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is a new variable. It is not in `contracts/cli.md` and not in `docs/` | Open, a decision for the owner of the feature |

## What must be true before the adapters leave the package

From what was observed:

1. **Each adapter file must carry its vendor client once the Sync package no longer provides it.**
   Today the NetBox file is 4,612 bytes and imports `pynetbox` from the image. When `pynetbox`,
   `pynautobot` and `prometheus-client` leave the dependencies of Sync, the image must be built again
   and each file inspected: it must then hold the client, and the NetBox plan of section E must be
   repeated with an image that holds no `pynetbox`. This run could not observe that state.
2. **Every stack that people use must register the files.** The development stack does after commit
   `d6b10c12`. The mode `dev.deps`, the demo and the nightly NetBox run were not started in this run.
3. **A configuration registered before its adapter had a version needs a move.** Every existing
   deployment is in that state on its first start with this release. This run only observed
   configurations registered after bootstrap. The move command and quickstart scenario 5, step 5 must
   be run for real before the fallback is removed.
4. **The `noexec` decision must be taken.** On a new hardened stack, IP Fabric and Microsoft Graph
   are already refused at this commit: bootstrap registers their files, a configuration uses the
   registered version, and the file cannot be loaded. The image holds no `ipfabric` and no
   `msgraph-sdk` (section A), so the module of the package could not import its client there either.
   Whether the fallback works for these two adapters anywhere was not verified.
5. `peeringmanager` and `webex` have no project at this commit, so nothing was observed for them.
6. The plan through the registered NetBox file equals the plan through the module in operation
   counts and read counters. A comparison of each operation was not made.

## Checks run

- `uv sync --extra dev --extra prefect --extra service`.
- `uv run invoke format`: no file changed after the last edit.
- `uv run invoke lint`: all linters ran; `ty` reported 38 warnings and exit code 0, none in a file
  that this run changed.
- `uv run ruff check .`: `All checks passed!`.
- `uv run pytest tests/service/test_settings_adapters.py tests/service/test_bootstrap_adapters.py
  tests/dev_stack/test_build_inputs.py tests/adapter_files/test_loading.py -q -n auto`, on the last
  code commit: `234 passed`.
- `tests/adapter_files` and the files of `tests/dev_stack` other than the smoke suite passed in the
  run described under "A mistake of this run": 1,112 passed, and the 21 failures were all in
  `tests/dev_stack/smoke/`.
- The 35 test files that name `Dockerfile`, `.dockerignore`, a Compose file, `/opt/infrahub-sync` or
  the build inputs, given one by one with `-m "not smoke and not docker and not integration and not
  network"`: `1047 passed, 26 errors`. The 26 errors are the fixtures of `tests/compose`, which stop
  with "INFRAHUB_SYNC_DOCKER_IMAGE and VERSION unset". They started no container.
- The full unit tier and the `docker` tests of `tests/image` were not run.

## Docker resources removed

- Compose project `e2e031dev`: 15 containers, the network `e2e031dev_default` and 8 volumes
  (`database_data`, `database_logs`, `object-store-data`, `postgres-data`, `storage_data`,
  `sync-ca-certificates`, `workflow_data`, `workflow_db`).
- Compose project `e2e031rel`: 8 containers, the network `e2e031rel_default` and 3 volumes
  (`object-store-data`, `postgres-data`, `sync-ca-certificates`).
- The image `infrahub-sync:e2e031`.

After the removal, no container, volume, network or image with `e2e031` in its name exists. The 16
containers of the other development stack and of the local NetBox were still running. The build cache
of Docker was left as it is.

## Second run, 2026-11-26: quickstart scenarios 3, 4 and 5

Run from 15:50 to 16:20 UTC on 2026-11-26.

### Set-up of the second run

- Image: `infrahub-sync:dev`, ID `sha256:793d02f1cd78...`, built with `uv run invoke dev.build` from commit
  `1a0fc83b` (the brief named `49a89942`; the head had moved by one code commit, the schedule warning of
  T107/T108). During the run, another agent committed `a735717f`, which changes only `spec.md` and two
  contracts. `git status --short infrahub_sync` was empty at the start and at the end, and the last commit that
  changes `infrahub_sync` is `1a0fc83b` (15:44 UTC, before the run), so the mounted source equals
  `1a0fc83b` for every run below.
- The stack `infrahub-sync-dev` was started with `uv run invoke dev.infrahub`. The development Compose file
  mounts the checkout's `infrahub_sync` over the installed package, so the code that ran is the source of
  the worktree.
- `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` is not in `development/docker-compose.yml`, and the invoke tasks
  pass only that file. To turn it on, `sync-api` and `sync-worker` were recreated with an override file
  outside the repository, which also mounts a directory of the host with one records file, read-only, at
  `/srv/qs031-records` in `sync-worker`:

    ```bash
    docker compose -f development/docker-compose.yml -f <scratch>/unsigned.override.yml \
      --profile sync --profile infrahub --project-name infrahub-sync-dev \
      up --detach --wait --no-deps --force-recreate sync-api sync-worker
    ```

- The CLI ran on the host with `INFRAHUB_SYNC_API_URL=http://127.0.0.1:8001` and
  `INFRAHUB_SYNC_API_TOKEN=<development admin token>`.
- The test adapter files were built with `infrahub-sync adapters build tests/fixtures/adapter_projects/sample/<version>`:
  `sample` 1.0.0 (`982d0793...0f9c`) and 1.1.0 (`3cb3cd97...a73f`). Version 1.1.0 no longer allows the
  setting `encoding`.
- Three packages, `qs031-a`, `qs031-b` and `qs031-c`, read `/srv/qs031-records/records.json` (two records
  under `tags`) with the source `sample`, and write `BuiltinTag` to the Infrahub of the stack with the
  stored credential `infrahub-token`. `qs031-c` also sets `encoding: "utf-8"`.

### H. Scenario 3: an adapter fix without a Sync release (T056)

Step 1. Image ID of the three Sync containers: `sha256:793d02f1cd78...`. `sync-api` and `sync-worker`
started at 15:52:36 UTC (after the override), `prefect-server` at 15:51:00.

Step 2.

```bash
infrahub-sync adapters register <scratch>/sample-1.0.0-py3-any.adapter.zip     # signature_state: none
infrahub-sync configs register <scratch>/qs031-{a,b,c}.yml --reason "..."       # each: adapter: sample 1.0.0
infrahub-sync configs version qs031-a <scratch>/qs031-a-v2.yml --reason "..."   # registry_version: 2
infrahub-sync schedules create --name qs031-sched --config qs031-a --version 1 --cron "* * * * *" --reason "..."
infrahub-sync schedules pause s-5891fb46383e485a921b5683be8f703a
```

The schedule was paused before its first start and resumed at step 6.

Step 3. `adapters register` of 1.1.0 answered `version: 1.1.0`, `signature_state: none`. `configs show`
printed `adapter: sample 1.0.0` for the three configurations.

Step 4. `adapters move sample --to 1.1.0 --reason "quickstart" --check`:

```text
configuration: qs031-a (20261126T1552-53e302ae): would-move from 1.0.0; validated versions 2 (latest), 1 (schedule qs031-sched)
configuration: qs031-b (20261126T1552-e5ecf531): would-move from 1.0.0; validated versions 1 (latest)
configuration: qs031-c (20261126T1552-ede02918): not-moved from 1.0.0; validated versions 1 (latest)
finding: 20261126T1552-ede02918 version 1: error undeclared-setting at /configuration/source/settings/encoding: adapter 'sample' contains unsupported declared settings for the source role: ["encoding"]
would_move: 2
not_moved: 1
already_moved: 0
```

The output of `configs show` and `configs versions` for the three configurations, and of `schedules show`,
was saved before and after the check: identical.

Step 5. Without a terminal, the command refuses to ask for confirmation ("standard input is not a terminal
... pass --yes"); it was run with `--yes`. Result: the same three lines with `moved`, and `moved: 2`,
`not_moved: 1`, `already_moved: 0`. Differences against the saved outputs:

- `configs show`: `adapter: sample 1.0.0` became `adapter: sample 1.1.0` for `qs031-a` and `qs031-b`;
  `qs031-c` unchanged.
- `configs versions qs031-a`: both versions now print `validated_with: sample 1.0.0, sample 1.1.0`; no new
  version. `qs031-b` the same for its one version. `qs031-c` unchanged.
- `schedules show`: unchanged.

Step 6.

| Run | Configuration | Trigger | Outcome | `runs show`, line `adapter:` |
| --- | --- | --- | --- | --- |
| `20261126T1553-f934cf95` | `qs031-a`, version 2 (moved) | manual plan | `planned` | `sample 1.1.0 sha256=3cb3cd97...a73f` |
| `20261126T1554-9d0e9574` | `qs031-c`, version 1 (not moved) | manual plan | `planned` | `sample 1.0.0 sha256=982d0793...0f9c` |
| `20261126T1554-f9ea172c` | `qs031-a`, version 1 | schedule, 15:54:00 | `applied` | `sample 1.1.0 sha256=3cb3cd97...a73f` |

The scheduled run is a `sync` run: it wrote the two tags to the branch `sync/qs031-sched-20261126-01b1ea`
and opened a proposed change. Both were deleted at the end of the run (see "State left").

Step 7. The same move again: `already-moved from 1.1.0` for `qs031-a` and `qs031-b`, `not-moved` for
`qs031-c` with its finding; `moved: 0`, `not_moved: 1`, `already_moved: 2`.

Step 8. `adapters move sample --to 1.0.0 --reason "quickstart" --config qs031-a --yes`: `moved from 1.1.0;
validated versions 2 (latest), 1 (schedule qs031-sched)`, `moved: 1`. The plan `20261126T1554-7224496c`
printed `adapter: sample 1.0.0 sha256=982d0793...0f9c`, `outcome: planned`.

Step 9. After step 8, the three Sync containers still ran image `sha256:793d02f1cd78...`, with the same
start times as in step 1 and a restart count of 0.

Deviation: the quickstart says "and confirm"; without a terminal the CLI needs `--yes`. That is the
documented behavior of the command, not a defect.

Result: pass.

### I. Scenario 4: removal (T082)

Step 1. The quickstart command lacks `--reason`, which `adapters remove` requires (the CLI stops with
"Missing option '--reason'"). With it:

```text
$ infrahub-sync adapters remove sample 1.0.0 --reason "quickstart" --yes
status: 409
code: adapter-version-in-use
message: a configuration uses the adapter version, so nothing was removed; move each configuration to another version with `infrahub-sync adapters move`, then remove this version
configuration: qs031-a (20261126T1552-53e302ae, version 2)
configuration: qs031-c (20261126T1552-ede02918, version 1)
schedule: qs031-sched (s-5891fb46383e485a921b5683be8f703a)
```

Step 2. `qs031-a` was moved to 1.1.0 with `adapters move`. `qs031-c` cannot move (its finding), so a
version without `encoding` was registered with `configs version qs031-c <package> --adapter-version 1.1.0`:
`registry_version: 2`, `validated_with: sample 1.1.0`. The removal then answered `state: removed`.
`adapters list --all --name sample` prints `sample 1.0.0 removed` and `sample 1.1.0 registered`. The
bucket holds only the object of 1.1.0 under `infrahub-sync/adapters/sample/`.

Step 3. `runs show` of the runs of step 3.6 and 3.8 that used 1.0.0 (`20261126T1554-9d0e9574`,
`20261126T1554-7224496c`) still prints `adapter: sample 1.0.0 sha256=982d0793...0f9c`.

Step 4. `aci 1.0.0.dev0+gcce0bd17`, origin `image`, used by no configuration, was removed. After
`uv run invoke dev.restart` (which recreates `sync-bootstrap`, `sync-api` and `sync-worker`; bootstrap
exited with code 0), `adapters list --all` prints `aci 1.0.0.dev0+gcce0bd17 removed image`. Bootstrap
did not register it again and logged no line for it.

Observed in addition: version 1 of `qs031-c` still sets `encoding`, and its configuration now uses
1.1.0. A plan of that version (`20261126T1556-41044fb4`) is refused at run start: `adapter_unavailable
(source sample)`, "The configuration version of the run is not valid for the adapter sample 1.1.0, which
its configuration uses now".

Deviation: the command in the quickstart omits the required `--reason`. The quickstart needs the
correction; the product behaves as the expected results say.

Result: pass.

### J. Scenario 5: refusals (T086)

#### With the default settings (development stack)

Step 1. `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` unset in `sync-api` (checked with `docker exec`).

```text
$ infrahub-sync adapters register sample-1.1.0-py3-any.adapter.zip
status: 422
code: adapter-signature-required
```

`adapters list --all` was identical before and after. The whole bucket was listed through the S3 API of
the stack (`127.0.0.1:9010`) before and after: 84 objects both times, identical lists.

Step 2. `tests/service/test_adapter_registration.py` uses the in-process `TestClient` only and sends no
request to a stack. `uv run pytest tests/service/test_adapter_registration.py -q`: `74 passed`. Each
refusal case asserts no row, no stored object and one refusal event. Every code that
`contracts/adapter-file.md` lists for registration appears in the test file. `adapter-load-failed` is
a code of the build command only, and `image-adapter-list-mismatch` a code of bootstrap only.

#### With unsigned adapter files allowed (development stack)

Step 1. A copy of the `sample` project with `name: netbox`, version 9.9.9, built with `adapters build`:

```text
status: 422
code: adapter-short-name-requires-signature
message: the name is the name of an adapter that OpsMill maintains, so the file needs an OpsMill signature; INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS does not change this
```

`adapters list --all` and the bucket (102 objects) were unchanged.

Step 2. One byte of the stored object of `sample` 1.1.0 was changed through the S3 API (same key, same
length; SHA-256 `3cb3cd97...` became `a27967b5...`). The worker held no cached copy. Plan of `qs031-b`,
run `20261126T1556-bb0b2a1c`:

```text
plan failed: AdapterLoadError
failure type: adapter_unavailable (source sample)
cause: The file of the adapter sample 1.1.0 does not have the size and the SHA-256 that its record states
phase: plan-failed
source_read: state=not_started
destination_read: state=not_started
```

The worker log holds `cannot be loaded for the run: adapter-checksum-mismatch`. The HTTP body of
`GET /api/runs/<run>` holds the code at `run.results.plan_failure.reason`, which answers the open
question of defect 10 above; `runs show` still prints only the sentence. After the original bytes were
put back, the plan `20261126T1557-25516ff6` was built with `adapter: sample 1.1.0 sha256=3cb3cd97...`.

Step 3. A package that sets `source.adapter: infrahub_sync_sample.adapter.SampleAdapter`:

```text
$ infrahub-sync configs register <scratch>/override.yml --reason "..."
error: configs-api
status: 422
code: configs-validation
family: validation
reason: <none>
mutation_id: <none>
```

The same package sent to `POST /api/configs` answers 422 with
`details.findings[0].code = "adapter-override-not-supported"`, location `/configuration/source/adapter`,
and the message "source.adapter is not supported: Sync loads the adapter that source.name names from its
registered version; register a configuration version without source.adapter". No configuration was
registered.

**Deviation: the finding is in the HTTP answer, but the CLI does not print it.** `_error_fields` in
`infrahub_sync/cli.py:360-370` prints only the status, code, family, reason and mutation identifier of a
`ConfigsAPIError`, not `details.findings`. `configs check` prints the same five lines, and so does
`configs check` of `qs031-c.yml` (with `encoding`, refused against `sample` 1.1.0), so the gap is not
specific to this finding. `contracts/cli.md:190` of this branch states that `configs register`,
`configs version` and `configs check` print the findings of a refused package. The lines
`infrahub_sync/cli.py:360-370` date from 2026-09-12, before this branch, so this branch did not
introduce the gap, but its contract is not met.

Step 4. A derived image, `FROM infrahub-sync:dev` with one more file copied into
`/opt/infrahub-sync/adapters/` (`qsderived-1.1.0-py3-any.adapter.zip`, a copy of `sample` with another
name, `root:root 0444`). Only the bootstrap service was started from it, against the database and the
bucket of the stack:

```bash
SYNC_IMAGE=infrahub-sync:qs031-derived docker compose -f development/docker-compose.yml \
  --profile sync --profile infrahub --project-name infrahub-sync-dev run --rm --no-deps sync-bootstrap
```

```text
adapter file of the image skipped: its checksum is not listed file=qsderived-1.1.0-py3-any.adapter.zip sha256=38838ebd...0776
```

`adapters list --all` shows no `qsderived`. The same was repeated on the root `docker-compose.yml` (next
part), where bootstrap reads the list of the Sync package and logs no development warning: same skipped
line, and the API lists 10 adapter versions, none named `qsderived`. The step was run with the bootstrap
service only, not with a full start of the stack from the derived image.

#### On the database of release 3.0.0a6 (root `docker-compose.yml`)

Steps 5 to 9 need a database written by the release before this one and the hardened Compose file. They
were run in a Compose project of this run, `qs031rel`, with its own ports (API 18021, Prefect 14241) and
credentials generated for the run. The project `sync-a6` that runs on this computer belongs to another
session and was not touched.

1. The root Compose file of commit `6d588c5b` (release 3.0.0a6, on `main`; this branch does not
   contain that commit, and its root Compose file still defaults to `3.0.0a5`) was started with the image
   `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a6`. An override file gives `sync-worker` the host name
   `host.docker.internal`.
2. With the CLI of that release (run inside its `sync-api` container): the stored credentials
   `netbox-token` and `infrahub-token` with the values of the development NetBox and Infrahub (passed
   through a pipe, not printed); the configuration `qs031-upgrade`, which is
   `examples/netbox_to_infrahub/package.yml` reading the local NetBox at `http://host.docker.internal:8082`
   and the Infrahub of the development stack at `http://host.docker.internal:8000`; a plan on 3.0.0a6
   (`20261126T1601-6b9ae8ad`, 1,688 operations); the schedule `qs031-upgrade-sched`, every minute,
   paused at once.
3. The same project was started again with the root Compose file of the worktree and the image
   `infrahub-sync:dev` (`793d02f1cd78...`), with the same volumes. Bootstrap registered the 10 adapter
   files of the image.

Step 5.

- `GET /api/health`: `status: healthy`; `adapters.status: degraded`,
  `adapters.configurations_without_adapter_version: 1`.
- `configs show qs031-upgrade`: `adapter: <none>`.
- Plan `20261126T1602-79dea33a`: `plan failed: AdapterLoadError`, `failure type: adapter_unavailable
  (source netbox)`, cause "The configuration uses no version of the adapter netbox: it was registered
  before the adapter had a registered version", `source_read: state=not_started`. Worker log: `cannot be
  loaded for the run: adapter-version-not-recorded`.
- After the move of step 7, the plan `20261126T1609-72585eec` was built: `outcome: planned`, 1,688
  operations, `adapter: netbox 1.0.0.dev0+g5c67bcf5 sha256=d8a98cb8...0319`. Health then:
  `adapters.status: ok`, 0 configurations without an adapter version.

Step 6. The schedule was resumed at 16:02:59 UTC. It started 7 runs, from 16:03 to 16:09, more than the 5
failed runs that stop a schedule. Each is listed by `runs list` (`scheduled sync-failed failed`), and
`runs show` gives `failure type: adapter_unavailable (source netbox)` for each of the seven. The cause
sentence and the hint were read for the last run (`20261126T1609-e3f25574`) only; the project is removed,
so the others cannot be read again. `runs list` prints no reason. The item of a refused run in
`GET /api/runs` holds the code in its `results` (checked on the development stack for the refused run
`20261126T1556-bb0b2a1c`: the item holds `adapter-checksum-mismatch`), and `runs list` has no option
that prints it. No branch was created in the Infrahub for these runs. `schedules show` after the seventh run:

```text
state: active
state_reason: <none>
consecutive_failures: 0
waiting_for_adapter_move: qs031-upgrade
adapter_move_adapter: netbox
adapter_move_reason: adapter-version-not-recorded
adapter_move_refused_run_id: 20261126T1609-e3f25574
warning: this schedule waits for an adapter move: the runs of the configuration qs031-upgrade (20261126T1601-fd91e827) are refused because they cannot load the adapter netbox (adapter-version-not-recorded); these runs do not count as failed runs
```

`schedules list` prints the same warning and a hint that names `adapters move netbox`.

Step 7. The schedule was paused (`schedules pause`), then `adapters move netbox --to
1.0.0.dev0+g5c67bcf5 --config qs031-upgrade --yes`: `moved from no adapter version; validated versions 1
(latest, schedule qs031-upgrade-sched)`, `moved: 1`. After the move and 70 seconds: `state: paused`, no
new run.

An administrator cannot put a schedule in the state `stopped`; only failed runs do. To check FR-041a on
that state, a second case ran on the development stack with unsigned files allowed: the configuration
`qs031-fail` reads a records file that does not exist, on `sample` 1.2.0 (a copy of 1.1.0, registered for
this), with a schedule every minute that writes to the default branch. Its runs failed at the source read
(`internal_error`), not for their adapter. After 5 runs (16:13 to 16:17 UTC): `state: stopped`,
`state_reason: repeated-failures`, `consecutive_failures: 5`. Then `adapters move sample --to 1.1.0
--config qs031-fail --yes` moved it. 75 seconds later: still `state: stopped`, `state_reason:
repeated-failures`, and no new run.

Step 8. On the worker of the root Compose file, `/var/lib/infrahub-sync-unpack` is a `tmpfs` without
`noexec` (`size=524288k`), and `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR=/var/lib/infrahub-sync-unpack`. The
configuration `qs031-msgraph` names `msgraphsync` with a stored credential whose value is not a real
secret, and a schema mapping to a kind that the destination does not have. Plan `20261126T1603-23ecf1dc`:

```text
adapter file read from the object store adapter=msgraphsync adapter_version=1.0.0.dev0+g17fdc804
adapter loaded for the run run_id=20261126T1603-23ecf1dc adapter=msgraphsync ... size_bytes=33235761 check_seconds=0.015 read_seconds=0.042 cache_write_seconds=0.01 unpack_seconds=1.535 record_seconds=0.006 import_seconds=0.181 load_seconds=1.79
```

The run then failed with `MissingMappedKindError`, as the mapping was made to do. No line with
`adapter-unpack-dir-noexec`. The unpack directory was empty after the run.

Step 9. Override file: `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR=/tmp/infrahub-sync/unpack` on `sync-worker`
(`/tmp/infrahub-sync` is a `noexec` tmpfs). Plan `20261126T1611-8af19bd2`:

```text
plan failed: AdapterLoadError
failure type: adapter_unavailable (source msgraphsync)
cause: The adapter msgraphsync 1.0.0.dev0+g17fdc804 holds compiled code, and the worker unpacks adapter files into a directory on a mount that does not allow loading compiled code (noexec)
hint: Set INFRAHUB_SYNC_ADAPTER_UNPACK_DIR on every worker to a directory on a mount that allows it, then plan again.
```

Worker log:

```text
adapter not loaded for the run run_id=20261126T1611-8af19bd2 adapter=msgraphsync ... cause=adapter-unpack-dir-noexec file_source=object_store size_bytes=33235761 check_seconds=0.013 read_seconds=0.033 cache_write_seconds=0.009 load_seconds=0.054
service run 20261126T1611-8af19bd2 stage=plan outcome=failed; next step: Set INFRAHUB_SYNC_ADAPTER_UNPACK_DIR on every worker to a directory on a mount that allows it, then plan again.
```

The line has no `unpack_seconds`, and the whole load took 0.054 seconds against 1.535 seconds of unpack in
step 8, so the refusal came before the unpack. This closes defect 8 above. The setting is named in the
`next step` line and in the hint, not in the line with the cause code.

Result: every expected result was observed, with two deviations:

- Step 3: the finding `adapter-override-not-supported` is in the HTTP answer but not in the CLI output
  (`infrahub_sync/cli.py:360-370`).
- Step 4: only the bootstrap service was started from the derived image, not a full stack.
- Step 6: `runs list` lists each refused run without its reason; the reason is in `runs show` and in
  the HTTP item.

T086 stays unchecked: the CLI does not meet `contracts/cli.md:190` for step 3.

Fixed on 2026-11-26, after this run and checked with unit tests only (scenario 5 was not run again on a
stack): `configs register`, `configs version` and `configs check` print each finding of a refused
package, and `runs list` prints `reason: CODE` for a run refused for its adapter. T086 is checked.

### State left by the second run

- Development stack `infrahub-sync-dev`: running, healthy, image `sha256:793d02f1cd78...`, recreated with
  `uv run invoke dev.restart` at the end (the worker is on `infrahub-sync-netbox_default` again), so the override file is no longer applied
  (`INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` unset, no records mount).
- Left in its database and bucket, because no command removes them:
    - the configurations `qs031-a`, `qs031-b`, `qs031-c` and `qs031-fail`, which use `sample` 1.1.0;
    - `sample` 1.1.0, registered (in use), and `sample` 1.0.0 and 1.2.0, removed;
    - `aci 1.0.0.dev0+gcce0bd17`, origin `image`, removed by scenario 4. This cannot be reversed on this
      stack: bootstrap does not register a removed image version again, and a file named `aci` needs an
  OpsMill signature to be registered through the API;
    - the runs of this section, and the audit events of the refused registrations.
- Deleted: the schedules `qs031-sched` and `qs031-fail-sched` (`state: deleted`); in the Infrahub of the
  stack, the branch `sync/qs031-sched-20261126-01b1ea` and its proposed change, which the scheduled run of
  scenario 3 created. The runs of `qs031-fail-sched` wrote nothing.
- Removed: the Compose project `qs031rel` with its containers, network and volumes
  (`qs031rel_postgres-data`, `qs031rel_object-store-data`, `qs031rel_sync-ca-certificates`), and the
  image `infrahub-sync:qs031-derived`.
- Not touched: the projects `sync-a6`, `hivemind-rc2-local` and `infrahub-sync-netbox`. The NetBox was
  only read, by the plans of `qs031-upgrade`.

## Third run, 2026-11-26: the NetBox plan without `pynetbox` (T063) and the hash duration (T106)

Run from about 16:35 to 16:42 UTC on 2026-11-26 (the first recorded time is the registration of
`t063-pre` at 16:35:56), from commit `ec6cc13c`.

### K. The NetBox plan after `pynetbox` left the Sync package and the image (T063)

Set-up:

- Before the rebuild, the stack `infrahub-sync-dev` ran image `793d02f1cd78...`. In it, `import pynetbox`
  gave 7.9.0, and the NetBox file `1.0.0.dev0+g5c67bcf5` held 6 members (section A lists them: no
  `pynetbox`).
- On that stack, the configuration `t063-pre` was registered: `.netbox/from-netbox.local.yml`, written by
  `uv run invoke netbox.demo-package --dev-stack`, with only its name changed. It answered
  `adapter: netbox 1.0.0.dev0+g5c67bcf5`. This is a configuration registered before the change.
- `uv run invoke dev.build` built `infrahub-sync:dev`, ID `sha256:09591ac7e864...`. `uv run invoke
  dev.restart` recreated `sync-bootstrap`, `sync-api` and `sync-worker` on it. `prefect-server` was not
  recreated and still runs `793d02f1cd78...`; it loads no adapter.

Image:

- `docker exec <container> python -c "import pynetbox"` answers `ModuleNotFoundError: No module named
  'pynetbox'` in `sync-api` and in `sync-worker`.
- The new NetBox file `netbox-1.0.0.dev0+gedbde6f4-py3-any.adapter.zip` is 60,434 bytes with 33 members,
  among them `pynetbox` and `pynetbox-7.9.0.dist-info`.
- Bootstrap logged `adapter file of the image registered adapter=netbox version=1.0.0.dev0+gedbde6f4`
  (and the same for a new `msgraphsync` version, `1.0.0.dev0+g8b31500e`). `adapters list --all --name
  netbox` prints both versions, `g5c67bcf5` and `gedbde6f4`, `registered`, origin `image`.

Plans, all against the local NetBox (read only) and an empty branch `t063-netbox` of the stack's Infrahub:

| Run | Configuration | Adapter version | Outcome | Operations |
| --- | --- | --- | --- | --- |
| `20261126T1637-bb3f9954` | `t063-pre`, before the move | `g5c67bcf5` (no `pynetbox`) | `failed` | none |
| `20261126T1637-4c4738e2` | `t063-pre`, after the move | `gedbde6f4` | `planned` | 1,688 |
| `20261126T1638-8f023d2f` | `t063-post`, registered after the rebuild | `gedbde6f4` | `planned` | 1,688 |

The plan before the move:

```text
plan failed: AdapterLoadError
failure type: adapter_unavailable (source netbox)
cause: The adapter netbox 1.0.0.dev0+g5c67bcf5 requires a library that neither its file nor this Sync release has
hint: Ask an administrator to move the configuration to another version with `infrahub-sync adapters move netbox --to <version> --reason <text>`, then plan again.
```

Worker log: `adapter not loaded for the run ... adapter_version=1.0.0.dev0+g5c67bcf5
cause=adapter-library-missing load_seconds=0.01`.

The move:

```text
$ infrahub-sync adapters move netbox --to 1.0.0.dev0+gedbde6f4 --config t063-pre --reason "..." --yes
configuration: t063-pre (20261126T1635-1e0770af): moved from 1.0.0.dev0+g5c67bcf5; validated versions 1 (latest)
moved: 1
```

Both plans that were built have `by_action: create=1688`, no problem and no left-out operation, and the
same operations of each kind as section E: `BuiltinTag=27, DcimCircuit=29, DcimDevice=44,
DcimDeviceType=14, DcimPlatform=3, InterfaceLag=26, InterfacePhysical=1119, IpamAggregate=4,
IpamIPAddress=180, IpamNamespace=6, IpamPrefix=90, IpamRouteTarget=12, IpamVLAN=24, IpamVLANGroup=7,
IpamVRF=6, LocationRack=42, LocationSite=24, OrganizationManufacturer=14, OrganizationProvider=9,
OrganizationRIR=8`. `runs show 20261126T1637-4c4738e2` prints `adapter: netbox 1.0.0.dev0+gedbde6f4
sha256=f419d394...c492`, and so does `runs show 20261126T1638-8f023d2f`; both have `outcome: planned`.
The loading line of `20261126T1637-4c4738e2`:

```text
adapter loaded for the run run_id=20261126T1637-4c4738e2 adapter=netbox adapter_version=1.0.0.dev0+gedbde6f4 file_source=object_store size_bytes=60434 check_seconds=0.016 read_seconds=0.01 cache_write_seconds=0.001 unpack_seconds=0.012 record_seconds=0.006 import_seconds=0.036 load_seconds=0.08
```

The image holds no `pynetbox`, so the `pynetbox` that read NetBox is the one in the file. The import of
`pynetbox` itself was not traced.

What this shows: a configuration registered before the change stays on the old NetBox file and is
refused with `adapter-library-missing`, not with `adapter-version-not-recorded`. That code applies to a
configuration with no adapter version (section J, step 5). Either way, one `adapters move` fixes it.

Result: pass, 1,688 operations, the same as section E.

### L. Load durations of `msgraphsync` from the cache of the worker (T106)

Set-up: Compose project `t106rel`, the root `docker-compose.yml` of `ec6cc13c`, image `infrahub-sync:dev`
(`09591ac7e864...`), API port 18031, Prefect port 14251, credentials generated for the run and deleted
after it. An override file gives `sync-worker` the host name `host.docker.internal`. In the worker,
`INFRAHUB_SYNC_ADAPTER_UNPACK_DIR=/var/lib/infrahub-sync-unpack`, a `tmpfs` without `noexec`
(`size=524288k`). Bootstrap registered the 10 adapter files of the image.

The configuration `t106-msgraph` is `examples/msgraphsync_to_infrahub/config.yml` with the Infrahub of the
development stack as its destination (`http://host.docker.internal:8000`), a stored credential
`entra-application` whose value is not a real secret, and the stored credential `infrahub-token`. The
Identity schema is not loaded in that Infrahub, so each plan loads the adapter and then fails with
`MissingMappedKindError`.

Three plans in a row, `msgraphsync 1.0.0.dev0+g8b31500e`, file of 33,240,170 bytes:

| Run | File source | read | hash | unpack | import | load |
| --- | --- | --- | --- | --- | --- | --- |
| `20261126T1640-b4f753a5` | object store | 0.041 (includes the hash) | — | 1.590 | 0.196 | 1.868 |
| `20261126T1640-7b89f74a` | cache of the worker | 0.004 | 0.010 | 0.974 | 0.143 | 1.148 |
| `20261126T1640-620fa430` | cache of the worker | 0.007 | 0.010 | 0.811 | 0.144 | 0.990 |

Durations in seconds, from the line `adapter loaded for the run`. The second run's line:

```text
adapter loaded for the run run_id=20261126T1640-7b89f74a adapter=msgraphsync adapter_version=1.0.0.dev0+g8b31500e file_source=cache size_bytes=33240170 check_seconds=0.011 read_seconds=0.004 hash_seconds=0.01 unpack_seconds=0.974 record_seconds=0.006 import_seconds=0.143 load_seconds=1.148
```

The unpack is the largest step: 0.974 seconds of 1.148 in the second run, about 85%. The hash of the 33 MB
file takes 0.010 seconds. After the runs, the unpack directory was empty, and the cache held one file,
`a068df0c...a573.zip`.

### State left by the third run

- Development stack `infrahub-sync-dev`: running, healthy. `sync-bootstrap`, `sync-api` and `sync-worker`
  run image `09591ac7e864...` (commit `ec6cc13c`), and the worker is on `infrahub-sync-netbox_default`.
  `prefect-server` still runs `793d02f1cd78...`.
- Left in its database and bucket: the configurations `t063-pre` and `t063-post`, which use `netbox
  1.0.0.dev0+gedbde6f4`; the registered versions `netbox 1.0.0.dev0+gedbde6f4` and `msgraphsync
  1.0.0.dev0+g8b31500e` from bootstrap; the three runs of section K.
- Deleted: the branch `t063-netbox` of the stack's Infrahub, which the plans did not write to.
- Removed: the Compose project `t106rel`, with its containers, network and volumes. No image was derived.
- Not touched: the projects `sync-a6`, `hivemind-rc2-local` and `infrahub-sync-netbox`. The NetBox was
  only read.

## Fourth run, 2026-11-26: quickstart scenarios 1, 2 and 6 (T077) and the reused copy (T109)

Run from 20:40 to 21:00 UTC on 2026-11-26.

### Set-up of the fourth run

- Image `infrahub-sync:t077-80ccc151`, ID `sha256:1c339c90b22d...`, 990,562,363 bytes, built from commit
  `80ccc151` with the three build arguments that the label tests need:

    ```bash
    docker build --progress=plain -t infrahub-sync:t077-80ccc151 --build-arg VERSION=t077-80ccc151 \
      --build-arg REVISION=80ccc1515780e3cbe98dbbb40b917404dfe1d68b \
      --build-arg CREATED=2026-11-26T20:40:15Z -f Dockerfile .
    ```

  The build context is the working tree. At the start it was clean. When the build ended, another agent had
  changed `docs/docs/development/knowledge/repository-tour.md`; no `COPY` of the `Dockerfile` names `docs/`.
  During the run, another agent committed `b92bc6a6`, `a5fd1c59` and `cd7963cc`. Under `infrahub_sync` and
  `adapters`, they change five files: two adapter `README.md` files and the docstrings and comments of
  `infrahub_sync/plugin_loader.py` (diff read whole), `infrahub_sync/configuration/models.py` and
  `infrahub_sync/configuration/conversion.py` (diff read in part).
- The adapter stage built ten files in 41.3 seconds. `/opt/infrahub-sync/adapters` is 37,092 KiB, each file
  `root:root 0444`. `msgraphsync 1.0.0.dev0+g02976d20` is 33,240,078 bytes; `netbox 1.0.0.dev0+gedbde6f4` is
  60,434 bytes.
- **The development stack was not rebuilt.** At 20:38 UTC, `sync-api` and `sync-worker` of
  `infrahub-sync-dev` had been recreated at 19:47 UTC by another session, from the worktree
  `.worktrees/demo-prepare-branch` (its `infrahub_sync` is mounted), and `sync-api` had exited with code 1.
  `dev.build` retags `infrahub-sync:dev`, which that worker runs, and `dev.restart` replaces its containers.
  The NetBox plan of scenario 2 ran instead on a release project of this run, from the root
  `docker-compose.yml`. That file mounts no source, so the image itself is under test. The team lead was told.
- Release project `t077rel`: the root `docker-compose.yml` of the worktree, the image above, API port 18041,
  Prefect port 14261, credentials generated for the run (the commands of the Compose quickstart) in an env file
  outside the repository, deleted at the end. An override file gives `sync-worker` the host name
  `host.docker.internal`:

    ```bash
    docker compose -p t077rel --env-file <scratch>/t077.env -f docker-compose.yml \
      -f <scratch>/override.yml up -d --wait --wait-timeout 420
    ```

- The CLI of the worktree ran on the host with `INFRAHUB_SYNC_API_URL=http://127.0.0.1:18041` and the admin
  token of the run, read from a file.
- Stored credentials `netbox-token` and `infrahub-token`: the development values of the repository
  (`tasks.netbox.netbox_token`, `tasks.dev.PUBLIC_INFRAHUB_ADMIN_TOKEN`), piped into
  `credentials create --token-stdin`, never printed.
- Source: the local NetBox (`infrahub-sync-netbox`, read only) at `http://host.docker.internal:8082`.
  Destination: the Infrahub of `infrahub-sync-dev` at `http://host.docker.internal:8000`, branch
  `t077-netbox`, created empty for this run through GraphQL (`BranchCreate`) and deleted at the end. The plans
  only read it.
- The outbound network of `t077rel` was not closed. Scenarios 1 and 6 were run again with no outbound
  network on a third project, `t077off` (section Q).

### M. The image and Compose test suites

```bash
INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=t077suite INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync \
  VERSION=t077-80ccc151 uv run pytest -m docker tests/image tests/compose -p no:cacheprovider -rfEs
```

`64 passed, 443 deselected in 69.82s`, no failure and no skip. 21 of the passes are
`tests/image/test_no_vendor_client.py` (T075). The earlier run at `931fb533` had 47 passes. Since then, two
Docker tests were removed with the NetBox and Nautobot modules, each with two cases:
`test_the_image_can_import_every_bundled_source_adapter` (`tests/image/test_image_artifact.py`) and
`test_the_worker_container_gives_the_released_credential_to_the_real_adapter`
(`tests/compose/test_source_credentials.py`). 47 − 4 + 21 = 64. The parameters of the second one at
`931fb533` were not read.

The suite does use fixed host ports: 8061 (API) and 4261 (Prefect) in `tests/compose/lifecycle.py`, and 8081
(the fixture Infrahub) in `tests/compose/conftest.py`. All three were free. Its Compose projects are named
`<prefix>-<instance>`, with the default prefix `infrahub-sync`, next to `infrahub-sync-dev` and
`infrahub-sync-netbox`. The run set the prefix that the suite offers for this case,
`INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=t077suite`. Afterwards no container, volume or network had `t077suite`
in its name.

Result: pass.

### N. Scenario 1: a new deployment has the maintained adapters (SC-003, SC-007)

Step 1. `t077rel` started on an empty database and an empty bucket. Bootstrap exited with code 0 and logged
`adapter file of the image registered` once for each of the ten files.

Step 2. `infrahub-sync adapters list`:

```text
aci             1.0.0.dev0+gcce0bd17  registered  image  image  py3-any              supported
genericrestapi  1.0.0.dev0+gaf253d20  registered  image  image  py3-any              supported
ipfabricsync    1.0.0.dev0+g55de8861  registered  image  image  cp313-linux_aarch64  supported
msgraphsync     1.0.0.dev0+g02976d20  registered  image  image  cp313-linux_aarch64  supported
nautobot        1.0.0.dev0+g36706d98  registered  image  image  py3-any              supported
netbox          1.0.0.dev0+gedbde6f4  registered  image  image  py3-any              supported
peeringmanager  1.0.0.dev0+g18f88010  registered  image  image  py3-any              supported
prometheus      1.0.0.dev0+g77c90fac  registered  image  image  py3-any              supported
slurpitsync     1.0.0.dev0+g2943a477  registered  image  image  py3-any              supported
webex           1.0.0.dev0+g38ecc79f  registered  image  image  py3-any              supported
```

Ten adapters, one version each, origin `image` (the columns are separated by tabs in the output).

Step 3. `examples/netbox_to_infrahub/package.yml` of the head, with only three lines changed (the name
`t077-netbox` and the two URLs), registered with `configs register`: `adapter: netbox 1.0.0.dev0+gedbde6f4`,
`validated_with: netbox 1.0.0.dev0+gedbde6f4`. The plan `20261126T2046-6e5b8199` was built (`outcome:
planned`, section O), and `runs show` prints:

```text
adapter: netbox 1.0.0.dev0+gedbde6f4 sha256=f419d394fa272256604861048b67c62ba503931b2d403d3edb3dbb2e0a06c492
```

Step 4. Beside the test of section M, the distributions of the image were listed with
`importlib.metadata` (122 distributions). Absent: `pynetbox`, `pynautobot`, `ipfabric`, `slurpit-sdk`,
`msgraph-sdk`, `msgraph-core`, `microsoft-kiota-abstractions`, `azure-identity`, `niquests`,
`urllib3-future`. No distribution name contains `netbox`, `nautobot`, `ipfabric`, `slurpit`, `kiota`,
`azure` or `msgraph`. Present: `prometheus_client` 0.26.0, required by `prefect` and `pydocket`.

Result: pass.

### O. Scenario 2: plans are identical before and after (SC-002)

Step 1. `uv run pytest tests/adapters_parity -q`: `145 passed, 2 skipped`. The two skips are the Linux
`ipfabricsync` files (`cp313` on `linux_x86_64` and `linux_aarch64`), which this macOS computer cannot load.

Step 2. `uv run pytest tests/configuration/test_declaration_parity.py -q`: `303 passed`.

The NetBox plan, against the local NetBox and the empty branch `t077-netbox`:

| Run | Stack | Adapter | Outcome | Operations |
| --- | --- | --- | --- | --- |
| `20261126T2046-6e5b8199` | `t077rel`, head image | `netbox 1.0.0.dev0+gedbde6f4` | `planned` | 1,688 |
| `20261126T2047-0c157e3b` | `t077rel`, head image | `netbox 1.0.0.dev0+gedbde6f4` | `planned` | 1,688 |
| `20261126T2049-e3cdf0f9` | `t077a6`, release 3.0.0a6 | none recorded (3.0.0a6 has no adapter registry; by inference, the `netbox` module of its Sync package) | `planned` | 1,688 |
| `20261126T2051-95dd8b62` | `t077a6`, head image after the upgrade and one move | `netbox 1.0.0.dev0+gedbde6f4` | `planned` | 1,688 |

Each of the four has `by_action: create=1688`, `left_out: 0`, `problems: 0`, and the same operations of each
kind as sections E and K:

```text
BuiltinTag=27, DcimCircuit=29, DcimDevice=44, DcimDeviceType=14, DcimPlatform=3, InterfaceLag=26,
InterfacePhysical=1119, IpamAggregate=4, IpamIPAddress=180, IpamNamespace=6, IpamPrefix=90,
IpamRouteTarget=12, IpamVLAN=24, IpamVLANGroup=7, IpamVRF=6, LocationRack=42, LocationSite=24,
OrganizationManufacturer=14, OrganizationProvider=9, OrganizationRIR=8
```

The two plans on `t077rel` have the same `plan_checksum` (`cad6839e...32f2`). The plan of 3.0.0a6 has another
checksum (`7684b4b0...d5a`). The checksum of the plan on the same configuration and deployment after the
upgrade and the move (`20261126T2051-95dd8b62`) was not captured, so the cause of the difference is not
known. The operations of each kind are equal.

A configuration with no adapter version. The project `t077a6` was started with the root Compose file of
commit `6d588c5b` (release 3.0.0a6) and the image `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a6`, API
port 18042, Prefect port 14262. With the CLI of that release, run inside its `sync-api` container (token passed
by environment name, not in the command), the two stored credentials were created and the configuration
`t077-upgrade` (the package above, renamed) was registered and planned (run `20261126T2049-e3cdf0f9` above).
The project was then stopped without removing its volumes and started again with the root Compose file of the
worktree and the head image. Bootstrap registered the ten adapter files.

- `GET /api/health`: `status: healthy`; `adapters: {"status": "degraded", "versions": [],
  "configurations_without_adapter_version": 1}`.
- `configs show t077-upgrade`: `adapter: <none>`.
- Plan `20261126T2050-fab11e96`:

    ```text
    plan failed: AdapterLoadError
    failure type: adapter_unavailable (source netbox)
    cause: The configuration uses no version of the adapter netbox: it was registered before the adapter had a registered version
    hint: Ask an administrator to move the configuration to a registered version with `infrahub-sync adapters move netbox --to <version> --reason <text>`, after registering a version with `infrahub-sync adapters register` when the adapter has none, then plan again.
    ```

  `runs show`: `source_read: state=not_started`, `destination_read: state=not_started`. `runs list` prints
  `reason: adapter-version-not-recorded` for the run. Worker log: `adapter not loaded for the run
  run_id=20261126T2050-fab11e96 adapter=netbox adapter_version=None cause=adapter-version-not-recorded
  load_seconds=0.004`.
- `adapters move netbox --to 1.0.0.dev0+gedbde6f4 --config t077-upgrade --reason "..." --yes`:
  `moved from no adapter version; validated versions 1 (latest)`, `moved: 1`.
- Plan `20261126T2051-95dd8b62`: `outcome: planned`, 1,688 operations (table above), `adapter: netbox
  1.0.0.dev0+gedbde6f4 sha256=f419d394...c492`. Health then: `adapters.status: ok`,
  `configurations_without_adapter_version: 0`.

Deviation: the NetBox plan ran on a release project, not on the development stack rebuilt from the head (see
the set-up).

Result: pass.

### P. Scenario 6: loading time (SC-008, T109)

The worker of `t077rel` runs as uid 10001. `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR=/var/lib/infrahub-sync-unpack`,
a `tmpfs` without `noexec` (`size=524288k`). Before each first plan, the worker was restarted with
`docker compose restart sync-worker`, and `/var/lib/infrahub-sync-unpack` was empty.

The configuration `t077-msgraph` is the package `t106-msgraph` of section L, renamed, with a stored credential
`entra-application` whose value is not a real secret. Each of its plans loads the adapter, then fails with
`MissingMappedKindError` (`failure type: internal_error`), because the Identity schema is not loaded in the
destination.

Durations in seconds, from the line `adapter loaded for the run`:

| Run | Adapter | File source | `copy_reused` | read | hash | unpack | verify | import | load |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `20261126T2046-6e5b8199` | `netbox`, first | object store | `False` | 0.005 | — | 0.004 | — | 0.009 | 0.040 |
| `20261126T2047-0c157e3b` | `netbox`, second | cache | `True` | 0.0 | 0.0 | — | 0.003 | 0.010 | 0.039 |
| `20261126T2047-f3e67cc4` | `msgraphsync`, first | object store | `False` | 0.032 | — | 1.131 | — | 0.146 | **1.343** |
| `20261126T2048-4578a9ca` | `msgraphsync`, second | cache | `True` | 0.003 | 0.010 | — | 0.370 | 0.131 | **0.535** |
| `20261126T2048-82494c83` | `msgraphsync`, third | cache | `True` | 0.003 | 0.010 | — | 0.357 | 0.129 | **0.518** |

The lines of the first and second `msgraphsync` runs:

```text
adapter file read from the object store adapter=msgraphsync adapter_version=1.0.0.dev0+g02976d20
adapter loaded for the run run_id=20261126T2047-f3e67cc4 adapter=msgraphsync adapter_version=1.0.0.dev0+g02976d20 file_source=object_store size_bytes=33240078 copy_reused=False check_seconds=0.012 read_seconds=0.032 cache_write_seconds=0.008 unpack_seconds=1.131 record_seconds=0.013 import_seconds=0.146 load_seconds=1.343
adapter file read from the cache of the worker adapter=msgraphsync adapter_version=1.0.0.dev0+g02976d20
adapter loaded for the run run_id=20261126T2048-4578a9ca adapter=msgraphsync adapter_version=1.0.0.dev0+g02976d20 file_source=cache size_bytes=33240078 copy_reused=True check_seconds=0.012 read_seconds=0.003 hash_seconds=0.01 verify_seconds=0.37 record_seconds=0.009 import_seconds=0.131 load_seconds=0.535
```

After the runs, `/var/lib/infrahub-sync-unpack/copies` holds the copy of the `msgraphsync` file, named by its
SHA-256 (`82d268d3...15af`, a directory and four files with the suffixes `.bytes`, `.make`, `.use` and
`.zip`), and the directory takes 184,448 KiB (`du -sk`) of the 524,288 KiB of the `tmpfs`. The cache of the
worker (`/var/lib/infrahub-sync/adapters`) holds the file of the same checksum.

Against the expected values: first load under 5 seconds (1.343 for `msgraphsync`, 0.040 for `netbox`), later
load under 1 second (0.535 and 0.518 for `msgraphsync`, 0.039 for `netbox`). With the copy reused, the
verification (0.36 to 0.37 seconds) replaces the unpack (1.131 seconds). Section L measured 1.148 and 0.990
seconds for the later runs before T109.

Observation: one `msgraphsync` copy takes about 35% of the unpack `tmpfs` of the root Compose file. How the
copies of `msgraphsync`, `ipfabricsync` and other files with compiled code fit in 512 MiB together was not
measured.

Result: pass. SC-008 is met for the largest maintained adapter file on the release Compose file.

### Q. Scenarios 1 and 6 with no outbound network (SC-003)

SC-003 asks for a first plan "in a new deployment without internet access". Project `t077off`: the root
`docker-compose.yml`, the same image, new credentials, and an override file that makes the default network of
the project `internal: true`. Every service of the root Compose file is on that network only. Two relays
(`alpine/socat:1.8.0.3`), each on the internal network and on a second, ordinary network, forward one port
each: `relay-netbox:8082` to the local NetBox and `relay-infrahub:8000` to the Infrahub of `infrahub-sync-dev`.
The packages name these two addresses. `sync-api` publishes no port on an internal network, so the CLI of the
image ran inside its `sync-api` container (`docker exec`, token passed by environment name).

From the worker, with Python `socket.create_connection`:

```text
1.1.1.1 443 refused: OSError [Errno 101] Network is unreachable
pypi.org 443 refused: gaierror [Errno -3] Temporary failure in name resolution
host.docker.internal 8082 refused: gaierror [Errno -3] Temporary failure in name resolution
relay-netbox 8082 connected
relay-infrahub 8000 connected
```

- Bootstrap exited with code 0 and logged `adapter file of the image registered` 10 times. `adapters list`
  printed the same ten lines as section N.
- After the configurations and the three stored credentials, and no adapter command, the NetBox plan
  `20261126T2056-f795e8d4` was built: `outcome: planned`, `by_action: create=1688`, the same operations of
  each kind as section O, `adapter: netbox 1.0.0.dev0+gedbde6f4 sha256=f419d394...c492`. A second plan,
  `20261126T2056-d20211b3`, gave the same.
- Load times, in seconds, after a restart of the worker with an empty unpack directory:

| Run | Adapter | `copy_reused` | read | unpack | verify | import | load |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `20261126T2056-f795e8d4` | `netbox`, first | `False` | 0.006 | 0.010 | — | 0.011 | 0.047 |
| `20261126T2056-d20211b3` | `netbox`, second | `True` | 0.0 | — | 0.003 | 0.010 | 0.029 |
| `20261126T2057-cfeb2f86` | `msgraphsync`, first | `False` | 0.045 | 2.369 | — | 0.191 | **2.635** |
| `20261126T2057-107ff6b0` | `msgraphsync`, second | `True` | 0.007 | — | 0.453 | 0.142 | **0.636** |
| `20261126T2057-301971aa` | `msgraphsync`, third | `True` | 0.007 | — | 0.376 | 0.141 | **0.556** |

The first `msgraphsync` unpack took 2.369 seconds here against 1.131 seconds in section P, on the same image
and the same host. Each number is one measurement; the cause of the difference was not looked for. Both are
under 5 seconds.

Deviation: the source and the destination were reached through two relays, because they run outside the
project. The relays forward only those two ports.

Result: pass for SC-003 and SC-008 with no outbound network.

### State left by the fourth run

- Removed: the Compose projects `t077rel`, `t077a6` and `t077off`, with their containers, networks and
  volumes; the branch `t077-netbox` of the Infrahub of `infrahub-sync-dev` (created twice, deleted twice); the
  env files with the generated credentials; the image `alpine/socat:1.8.0.3`, pulled for section Q. No
  container, volume or network with `t077` in its name remains.
- Kept: the image `infrahub-sync:t077-80ccc151` (`1c339c90b22d...`), built from the head, not derived. No
  image was derived.
- Not touched: `infrahub-sync-dev` (its Sync containers belong to another session; its Infrahub was read and
  gained and lost one branch), `sync-a6`, `hivemind-rc2-local`, `hivemind-rc2-s3`, and `infrahub-sync-netbox`,
  which was only read.

## Fifth run, 2026-11-29: the checks owed on the head and the Nautobot plan (T064)

Run on 2026-11-29 on commit `ae4bf9668`, on macOS arm64 with OrbStack (Docker 29.8.2). Two sessions took
part:

- The session that led the work built the image and ran the image and Compose test suites. Section R gives
  its results as it reported them. No other file records them.
- An agent ran the commands of the set-up below, the listing of section R and the plans of section S, from
  about 10:03 to 10:11 UTC. What these parts state was observed by that agent, unless a line says
  otherwise.

### Set-up of the fifth run

- Docker: the product owner started OrbStack on 2026-11-29 (session record).
- Image `infrahub-sync-lock-check:3.0.0a6`, ID `sha256:60197cad73d7...`, 989,435,228 bytes. The session that
  led the work built it with the commands of `handoff.md`, "Checks owed" (session record). Its labels were
  read with `docker image inspect`: `revision` is `ae4bf9668909738c0aa9fd60442f79e041cc81de`, which is the
  output of `git rev-parse HEAD`; `created` is `2026-11-29T09:43:46Z`; `version` is `3.0.0a6`.
- Infrahub of the run, project `t064infrahub`: the two Infrahub files of the development stack, Infrahub
  1.11.9, published on `127.0.0.1:18064`, with the public development token of the repository. The command
  ran without `VERSION` in its environment, because the Infrahub file reads `VERSION` for its own image.
  The services were healthy after about 50 seconds:

    ```bash
    COMPOSE_PROFILES=infrahub INFRAHUB_PORT=18064 docker compose -p t064infrahub \
      -f development/docker-compose.infrahub.yml -f development/docker-compose.infrahub-ports.yml \
      up -d --wait --wait-timeout 420 infrahub-server task-worker
    ```

- Release project `t064rel`: the root `docker-compose.yml` of the worktree, the image above, API port
  18065, Prefect port 14264, credentials generated for the run (the commands of the Compose quickstart) in
  an env file outside the repository, deleted at the end. An override file gives `sync-api` and
  `sync-worker` the host name `host.docker.internal`. The start took 21 seconds (10:05:52 to 10:06:13 UTC):

    ```bash
    docker compose -p t064rel --env-file <scratch>/t064.env -f docker-compose.yml \
      -f <scratch>/override.yml up -d --wait --wait-timeout 420
    ```

- The CLI of the worktree ran on the host with `INFRAHUB_SYNC_API_URL=http://127.0.0.1:18065` and the admin
  token of the run, read from the env file by a script and never printed.
- Stored credentials, each piped into `credentials create --token-stdin` and never printed:
    - `nautobot-token`: the public token of the Nautobot demo server, read from
      `examples/nautobot-v2_to_infrahub/config.yml`;
    - `infrahub-token`: the public development token of the repository
      (`tasks.dev.PUBLIC_INFRAHUB_ADMIN_TOKEN`).
- Source: `https://demo.nautobot.com`, read only. `GET /api/status/` answered `200` with
  `nautobot-version: 3.2.10`, and `GET /api/dcim/devices/?limit=1` answered `count: 1305`.
- Destination: the Infrahub of `t064infrahub` at `http://host.docker.internal:18064`, branch `main`. Only
  schemas were loaded into it, no data. The plans only read it.

### R. The image and Compose checks on the head

Reported by the session that led the work, on `ae4bf9668` with Python 3.13.5 (session record):

- The image tests:

    ```bash
    INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync-lock-check VERSION=3.0.0a6 uv run pytest -m docker tests/image -q
    ```

  `60 passed, 48 deselected in 40.22s`.
- The Compose suite:

    ```bash
    INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=check031 INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync-lock-check \
      VERSION=3.0.0a6 uv run pytest -m "docker or compose" tests/compose -q
    ```

  `68 passed, 322 deselected, 15 warnings in 813.46s (0:13:33)`. Afterwards no container, volume or network
  had `check031` in its name.
- The 322 other tests of `tests/compose` pass without Docker: `-m "not docker and not compose"` gave
  `322 passed`.
- The handoff of 2026-11-29 said that the Compose suite last passed at `f44fe19b2` with 128 passed
  (session record). The selection `-m "docker or compose" tests/image tests/compose` collects 128 tests
  on the head (`--collect-only`: `128/498 tests collected`), and this run passed 60 of them in
  `tests/image` and 68 in `tests/compose`. The selection of the run at `f44fe19b2` is not recorded.

Observed by the agent, with the third command of `handoff.md`, "Checks owed":

```bash
docker run --rm infrahub-sync-lock-check:3.0.0a6 sh -c \
  'ls -l /opt/infrahub-sync/adapters && cat /opt/infrahub-sync/image_adapters.json'
```

`/opt/infrahub-sync/adapters` holds ten files, each `root root`, mode `0444`:

| Adapter | Version | Platform | Bytes |
| --- | --- | --- | --- |
| `aci` | `1.0.0.dev0+gcce0bd17` | `py3-any` | 6,962 |
| `genericrestapi` | `1.0.0.dev0+gaf253d20` | `py3-any` | 4,769 |
| `ipfabricsync` | `1.0.0.dev0+g55de8861` | `cp313-linux_aarch64` | 4,486,860 |
| `msgraphsync` | `1.0.0.dev0+g5d7dc2de` | `cp313-linux_aarch64` | 33,235,669 |
| `nautobot` | `1.0.0.dev0+g36706d98` | `py3-any` | 46,720 |
| `netbox` | `1.0.0.dev0+gedbde6f4` | `py3-any` | 60,434 |
| `peeringmanager` | `1.0.0.dev0+g18f88010` | `py3-any` | 6,863 |
| `prometheus` | `1.0.0.dev0+g77c90fac` | `py3-any` | 7,479 |
| `slurpitsync` | `1.0.0.dev0+g2943a477` | `py3-any` | 88,404 |
| `webex` | `1.0.0.dev0+g38ecc79f` | `py3-any` | 14,702 |

The list `image_adapters` of `image_adapters.json` has ten entries. They name the same ten adapters with the
same ten versions, each with a `sha256`. Against the list of section N, nine versions are the same, and
`msgraphsync` has another version (`g5d7dc2de`; section N had `g02976d20`).

Result: pass, on the word of the session that led the work for the two suites.

### S. The Nautobot plan with no `pynautobot` in the image (T064)

In the running project `t064rel`:

- `docker exec <container> python -c "import pynautobot"` answers `ModuleNotFoundError: No module named
  'pynautobot'` in `sync-api` and in `sync-worker`. Both containers run image `60197cad73d7...`.
  `importlib.metadata` lists 121 distributions there; no name contains `nautobot` or `netbox`.
- The Nautobot file `nautobot-1.0.0.dev0+g36706d98-py3-any.adapter.zip` is 46,720 bytes with 28 members.
  Their top-level names are `infrahub-sync-adapter.json`, `infrahub_sync_nautobot`,
  `infrahub_sync_nautobot-1.0.0.dist-info`, `pynautobot` and `pynautobot-2.7.2.dist-info`.
- Bootstrap exited with code 0 and logged `adapter file of the image registered` ten times. The line of
  Nautobot:

    ```text
    adapter file of the image registered adapter=nautobot version=1.0.0.dev0+g36706d98 sha256=6c8cecd6aa0763e0ba1dd4dd4dd6f13fad98936cdfc40256aeb606971b4fa475 signature_state=image
    ```

- `infrahub-sync adapters list` prints ten lines, one for each adapter of section R, each `registered`,
  origin `image`, `supported`. `GET /api/health` answers `status: healthy`.

Two configurations were registered and planned, both against `https://demo.nautobot.com` and the branch
`main` of the Infrahub of the run:

| Run | Configuration | Adapter version | Outcome | Operations |
| --- | --- | --- | --- | --- |
| `20261129T1007-4261be9a` | `t064-nautobot`: `examples/nautobot-v2_to_infrahub/config.yml`, converted | `1.0.0.dev0+g36706d98` | `failed`, before the source read | none |
| `20261129T1008-b930deb4` | `t064-nautobot-tutorial`: the package of the Nautobot tutorial | `1.0.0.dev0+g36706d98` | `planned` | 1,430 |

#### The example configuration is refused before the source read

`examples/nautobot-v2_to_infrahub/` holds a `config.yml` and generated Python files, and no schema file.
`docs/docs/adapters/nautobot.mdx` names the schema of the example: `models/examples/nautobot/nautobot-v2.yml`
of the branch `stable` of `opsmill/infrahub`. The repository holds a copy at
`frontend/vendor/infrahub/models/examples/nautobot/nautobot-v2.yml` (submodule commit `2577dc18d`). On
2026-11-29 the copy and the file of `stable` were compared with `cmp`: they are identical. The copy was
loaded into `main` with `infrahubctl schema load --wait 120`.

A copy of `config.yml`, outside the repository, was converted with
`infrahub-sync configs convert <copy> --destination-url http://host.docker.internal:18064 --yes`. The
package names `credential: nautobot-token` and `credential: infrahub-token` and holds no `token` key. Only
its name was then changed, to `t064-nautobot`. `configs register` answered `adapter: nautobot
1.0.0.dev0+g36706d98`, `validated_with: nautobot 1.0.0.dev0+g36706d98` and `registered_without_validation:
false`.

`configs validate <config-id> 1 --branch main` exits with code 1 and lists five findings, each with the code
`destination-schema-mismatch` and the severity `error`:

- `InfraRack`, `InfraDevice` and `InfraIPAddress` (mappings 7, 11 and 23): `no complete writable destination
  convergence identity; unusable components: no declared destination key. Map and select every component of
  a writable destination uniqueness constraint`;
- `InfraFrontPort` and `InfraRearPort` (mappings 25 and 26): `declares no attribute or relationship
  'status'`.

The plan `20261129T1007-4261be9a` failed 0.3 seconds into its preparation. `runs show` prints:

```text
adapter: nautobot 1.0.0.dev0+g36706d98 sha256=6c8cecd6aa0763e0ba1dd4dd4dd6f13fad98936cdfc40256aeb606971b4fa475
source_read: state=not_started
destination_read: state=not_started
plan_waiting: 8.5s
plan_preparing: stopped after 0.3s
plan failed: UnwritableConvergenceIdentityError
failure type: internal_error
```

Worker log:

```text
adapter loaded for the run run_id=20261129T1007-4261be9a adapter=nautobot adapter_version=1.0.0.dev0+g36706d98 file_source=object_store size_bytes=46720 copy_reused=False check_seconds=0.012 read_seconds=0.004 cache_write_seconds=0.001 unpack_seconds=0.003 record_seconds=0.005 import_seconds=0.009 load_seconds=0.033
RuntimeError: UnwritableConvergenceIdentityError: destination kind 'InfraRack': no complete writable destination convergence identity; unusable components: no declared destination key. Map and select every component of a writable destination uniqueness constraint
```

The adapter file was loaded, and the plan was refused before anything was read from Nautobot. The refusal
is the `InfraRack` finding of `configs validate`. `infrahub_sync/plan/keying.py` holds the text of the
message.

What was verified about the cause:

- This branch changes neither that file nor the example. The command below printed nothing; the merge
  base of the two is `7013bdf6e`:

    ```bash
    git diff --stat origin/feature/v3-develop...HEAD -- infrahub_sync/plan/keying.py examples/nautobot-v2_to_infrahub
    ```

- `git log origin/feature/v3-develop..HEAD -- infrahub_sync/plan/keying.py` lists no commit.
- The same plan was not run on `feature/v3-develop` in a stack, so whether it is refused there was not
  observed.
- Neither the example nor product code was changed to get a plan.

Defect of the example `examples/nautobot-v2_to_infrahub`, not of the adapter file: its mapping and the
schema that the adapter page names for it do not meet the identity rule of V3, so they cannot be planned
together. In that schema, the node `Rack` of the namespace `Infra` has no
`uniqueness_constraints` and no `human_friendly_id` (read in the file). `runs show` also prints the failure
as `internal_error` with no cause line; the cause is in the worker log and in `configs validate`.

#### The package of the Nautobot tutorial is planned

`docs/docs/tutorials/nautobot-to-existing-infrahub.mdx` holds a schema (`TestingSite`, `TestingDevice`) and
a package that maps `dcim.locations` and `dcim.devices`, with `depth: 1`. Both were copied from the page
with no change but three lines of the package: the name (`t064-nautobot-tutorial`) and the two URLs. The
schema was loaded into `main` of the Infrahub of the run.

- `configs register`: `adapter: nautobot 1.0.0.dev0+g36706d98`, `validated_with: nautobot
  1.0.0.dev0+g36706d98`.
- `configs validate <config-id> 1 --branch main`: exit code 0, `total_findings: 0`.
- `infrahub-sync plan --config t064-nautobot-tutorial --version 1 --branch main`: run
  `20261129T1008-b930deb4`. `runs show` prints:

    ```text
    phase: planned
    outcome: planned
    execution_state: completed
    adapter: nautobot 1.0.0.dev0+g36706d98 sha256=6c8cecd6aa0763e0ba1dd4dd4dd6f13fad98936cdfc40256aeb606971b4fa475
    source_read: state=succeeded mode=full started_at=2026-11-29T10:08:48.644726+00:00 ended_at=2026-11-29T10:09:22.863747+00:00 nodes=TestingDevice:1305,TestingSite:125
    destination_read: state=succeeded mode=full started_at=2026-11-29T10:08:48.645162+00:00 ended_at=2026-11-29T10:08:48.722459+00:00 nodes=TestingDevice:0,TestingSite:0
    plan_waiting: 5.8s
    plan_preparing: 0.9s
    plan_comparing: 0.1s
    plan_checking: 0.0s
    plan_saving: 0.2s
    ```

- `runs plan 20261129T1008-b930deb4`: `operations: 1430`, `by_action: create=1430`, `by_kind:
  TestingDevice=1305, TestingSite=125`, `left_out: 0`, `problems: 0`, `checksum_ok: true`, `plan_checksum:
  73ebdba0...3361`. The demo data changes, so another day gives other numbers.
- Worker log:

    ```text
    adapter file read from the cache of the worker adapter=nautobot adapter_version=1.0.0.dev0+g36706d98
    adapter loaded for the run run_id=20261129T1008-b930deb4 adapter=nautobot adapter_version=1.0.0.dev0+g36706d98 file_source=cache size_bytes=46720 copy_reused=True check_seconds=0.011 read_seconds=0.0 hash_seconds=0.0 verify_seconds=0.002 record_seconds=0.004 import_seconds=0.008 load_seconds=0.025
    Nautobot: Loading 125/125 dcim.locations
    Nautobot: Loading 1305/1305 dcim.devices
    Load: source read succeeded (full): 1430 nodes; TestingDevice 1305, TestingSite 125
    ```

Durations measured:

| What | Seconds |
| --- | --- |
| Load of the adapter file, first run (from the object store) | 0.033 |
| Load of the adapter file, second run (from the cache of the worker, copy reused) | 0.025 |
| Source read of the second run, 1,430 nodes from the demo server | 34.2 |
| Destination read of the second run | 0.08 |
| Second run, from its creation (10:08:41.9 UTC) to the end of its flow (10:09:23.9 UTC) | 42.0 |

The image holds no `pynautobot`, so the `pynautobot` that read Nautobot is the one in the file. The import
of `pynautobot` itself was not traced.

Deviations:

- The plan that was built is the plan of the tutorial package, not of
  `examples/nautobot-v2_to_infrahub/config.yml`, which is refused (above).
- The demo server runs Nautobot 3.2.10. The tutorial records a measured run with Nautobot 2.4.41, and the
  example is named for Nautobot 2.x.

Result: pass for T064. With no `pynautobot` in the image, a Nautobot plan was built through the registered
file `nautobot 1.0.0.dev0+g36706d98`: 1,430 operations.

### State left by the fifth run

- Removed: the Compose projects `t064rel` and `t064infrahub`, with their containers, networks and volumes;
  the env file with the generated credentials. No container, volume or network with `t064` in its name
  remains.
- Removed: the image `infrahub-sync-mrg031:cfx` (`317a0bfb93f8...`), which no container used.
- Kept: the image `infrahub-sync-lock-check:3.0.0a6` (`60197cad73d7...`), built from the head. No image
  was derived.
- Not present: the image `infrahub-sync:t077-80ccc151`, which the fourth run kept. `docker image inspect`
  answers `No such image`. Who removed it is not known.
- Not touched: `infrahub-sync-dev`, `infrahub-sync-netbox`, `sync-a6`, `hivemind`, `hivemind-rc2-auth`,
  `hivemind-rc2-local` and `hivemind-rc2-s3`. Their containers were stopped before the run and are stopped
  after it. `https://demo.nautobot.com` was only read.
- Nothing was applied: no `apply` and no `sync` ran.

## Sixth run, 2026-11-29: the live tiers on the head

Run on 2026-11-29 from about 18:56 to 20:49 UTC, on macOS arm64 with OrbStack (Docker 29.8.2) and Python
3.13.5, by one agent. The head was `876adfbd4` at the start. The agent committed one test fix during the
run (`1be136f8f`, section V), and then the records of the run. Each section names the commit that it ran
on. What this part states was
observed by that agent, unless a line says "read" or "not run".

The three tiers are the ones that `handoff.md` listed under "Checks that are still owed":

- tier 1: `uv run invoke dev.smoke`;
- tier 2: `uv run invoke tests.tests-integration`;
- tier 3: the suites of `.github/scripts/nightly_e2e.py` (`integration`, `smoke`, `saved-plan`,
  `from-netbox`, `v2-gate`).

Short result:

- No failure was found in a plan, an apply or a resume that goes through a registered adapter file. The
  NetBox demo import planned 1,687 operations and applied them, an interrupted apply was resumed, and the
  v2 gate passed.
- Two groups of integration tests still assumed a NetBox adapter inside the Sync package. One is fixed
  (`1be136f8f`). The other, the seven saved-plan tests, cannot run on the head and is not fixed.
- The nightly script cannot start the development stack as it is written. The base branch has the same
  defect. The five suites ran twice with one variable removed from the environment that the script
  builds: first for every command (section V), then only for the command that starts the stack
  (section Z). The second form is the nearer to the script, and it shows a second effect of the same
  defect in the smoke suite.
- The other failures are also on the base branch, or come from the set-up of the run.

### Set-up and isolation of the sixth run

Other sessions own stopped stacks on this computer (`infrahub-sync-dev`, `infrahub-sync-netbox`, `sync-a6`,
`hivemind*`). The nightly script calls `dev.destroy` and `netbox.seed`, which remove volumes. So every
command ran in Compose projects of its own:

- Development stack: project `t031live`, image `infrahub-sync:t031live`. Every command ran through a
  wrapper script in the scratch directory of the session. The wrapper sets `COMPOSE_PROJECT_NAME=t031live`
  and `SYNC_IMAGE=infrahub-sync:t031live`, and refuses to run when `development/netbox/netbox.local.env`
  does not name the NetBox project below.
    - `docker compose config` with these variables gave the project name `t031live`, eight volumes named
      `t031live_*`, the network `t031live_default` and no fixed container name.
    - `invoke dev.status` printed `Project     t031live` before the first start.
    - The smoke tests `test_scheduled_run.py` and `test_resume_interrupted_apply.py` run Docker Compose
      on the development file with no project name. They take the project from `COMPOSE_PROJECT_NAME`,
      so they acted on `t031live`.
- NetBox: project `t031live-netbox`, set by the line `COMPOSE_PROJECT_NAME=t031live-netbox` in
  `development/netbox/netbox.local.env` (ignored by git, created for the run, deleted at the end).
  `tasks/netbox.py` reads the project name from that file and not from the shell. The resolved file gave
  the volume `t031live-netbox_netbox-postgres-data` and the network `t031live-netbox_default`.
- The ports are the fixed ones (8001, 8000, 5440, 9010, 4230, and 8082 for NetBox). After each start of
  the stack and of NetBox, the running containers were listed with their Compose project label and their
  ports. At each check, the containers that published 8001, 8000 and 8082 were of `t031live` or
  `t031live-netbox`, and no container of another project ran.
- A side effect of `netbox.seed` that was known before the run: its last step connects the worker of the
  fixed project `infrahub-sync-dev` to the NetBox network (`attach_dev_worker` with the default project).
  From about 19:42 to 20:03 UTC, and again from about 20:39 to 20:48 UTC (section Z), the stopped
  container `infrahub-sync-dev-sync-worker-1` was connected to `t031live-netbox_default`. Each time
  `netbox.destroy` disconnected it. "State left by the sixth run" gives the
  comparison with the networks before the run.
- A container `t031live-volume-guard` (created by the session that led the work, never started) referenced
  the nine volumes of `infrahub-sync-dev` and `infrahub-sync-netbox` read-only during the run, so that
  Docker would refuse to remove them. It was removed at the end.
- The worker of `t031live` reached the NetBox of the run: from inside `t031live-sync-worker-1`,
  `http://netbox:8080/login/` answered `200`.
- Image: `dev.infrahub` built `infrahub-sync:t031live` (`sha256:3fb499aabc5f...`, created 18:56:37 UTC,
  build-inputs label `dab9312b7851...`) from the worktree at `876adfbd4`. The fix `1be136f8f` changes one
  test file, which is not a build input, and the image was not built again.
- On every start, `sync-bootstrap` registered the ten adapter files of the image
  (`adapter files of the image: 10 registered, 0 present already, 0 not listed`). The versions are the
  ten of section R.
- Tokens: the public development values of the repository, read from the resolved Compose file by the
  scripts and not printed.

### T. Tier 1: `dev.smoke` after `dev.infrahub`

On `876adfbd4`, with the two commands of the guide (`testing-tiers.md`, "Smoke"), each through the wrapper:

```bash
uv run --no-sync invoke dev.infrahub     # 18:56:26 to 18:57:35 UTC
uv run --no-sync invoke dev.smoke        # 18:57:51 to 19:04:53 UTC
```

Result: `5 failed, 21 passed, 33 deselected in 410.76s (0:06:50)`. No test skipped. The 33 deselected
tests are the tests of `tests/dev_stack/smoke` that have no `smoke` mark.

- 2 failed in `test_config_lifecycle.py`
  (`test_the_python_client_drives_the_registry_and_both_public_resources`,
  `test_raw_http_drives_the_registry_and_records_the_transcript`). Each compares the answer of
  `GET /configs/{id}/versions/1` with the `version` of the registration response. The first holds
  `declared_content`; the second is a reference and holds none.
    - Kind: the base branch has it too (read, not run on base). The branch does not change the two tests.
      It adds the field `validated_with` to `ConfigurationVersionResource` and to
      `ConfigurationVersionReferenceResource`; on both branches only the first class has
      `declared_content`, which is the one difference that the assertion reports. This is defect 6 of
      `handoff.md`.
- 3 failed in `test_netbox_package.py`
  (`test_the_shipped_netbox_package_registers_through_every_interface`,
  `test_the_netbox_package_validates_identically_through_every_interface`,
  `test_validating_the_netbox_package_reads_no_source`). The registration was refused with
  `422 credential-not-found`: the package names the stored credential `netbox-token`, and the stack held
  only `infrahub-token`.
    - Kind: set-up. `dev.infrahub` stores `netbox-token` only when the local NetBox runs or when
      `INFRAHUB_SYNC_DEV_NETBOX_TOKEN` is set (`development_credentials` in `tasks/dev.py`). Neither was
      the case. The "Smoke" section of the guide gives the two commands above and does not name this
      condition. The branch changes neither the tests, nor that function, nor that section.
    - With the credential stored (section V, suite `smoke`), two of the three pass and the third fails
      for the reason of defect 6.

### U. Tier 3: the nightly script does not start the development stack

On `876adfbd4`, as the workflow `workflow-nightly-e2e.yml` calls it, through the wrapper:

```bash
uv run --no-sync python .github/scripts/nightly_e2e.py verify-images      # exit 0
uv run --no-sync python .github/scripts/nightly_e2e.py suite integration  # failed after 60.7 s
```

- Observed: `dev.start --preset infrahub` failed twice (the script tries again once). The container
  `sync-bootstrap` exited with 1 and logged `refused: bundled-object-store-not-left-out`. `sync-api` and
  `sync-worker` stayed in the state `Created`.
- Cause:
    - `environment()` of the script adds `dev.host_environment(settings, "sync-worker")` to the
      environment of every command. That gives `INFRAHUB_SYNC_S3_ENDPOINT_URL=http://127.0.0.1:9010`, the
      address of the bundled object store as the host reaches it.
    - `development/docker-compose.yml` reads that variable
      (`${INFRAHUB_SYNC_S3_ENDPOINT_URL:-http://object-store:9000}`), so `dev.start` gives the host
      address to the three Sync containers. `docker inspect` showed it in the environment of
      `sync-bootstrap`.
    - Bootstrap refuses an endpoint whose host is not `object-store` while the bundled store runs
      (`infrahub_sync/service/bootstrap.py`).
- Kind: the base branch has it too.
    - The branch changes none of the three parts: its diff of the script is three comment lines, its
      diff of the development file adds one variable of `sync-bootstrap`, and it does not change
      `host_environment`.
    - With the `development/` files of `origin/feature/v3-develop` (`7013bdf6e`),
      `docker compose config` with that variable set gives `http://127.0.0.1:9010` to `sync-bootstrap`,
      `sync-api` and `sync-worker`. The script was not run against a base stack.
    - `gh run list` shows the last run of the workflow on 2026-10-15. On the base branch, the commit
      `8080e42ba` of 2026-11-14 is the one where the line of the development file and the refusal code
      appear.
- The four other suites call the same `start_stack(env)` with the same environment (read). They were not
  run in this form.
- Not fixed: the cause is not this branch.

### V. Tier 3: the five suites with one variable removed

To run the suites in spite of section U, a script in the scratch directory imports the nightly script,
removes `INFRAHUB_SYNC_S3_ENDPOINT_URL` from what `environment()` returns, and calls the script's own
`suite(name)`. Nothing else differs, and no file of the worktree was changed for it. The integration tests
do not read that variable: they read `INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_ENDPOINT_URL`, which stays. These
results are therefore not a pass of the nightly script as it is written.

In this section the variable is removed for every command of the script, the test processes included.
Section Z repeats the five suites with the variable removed only for `invoke dev.start`. No failure and no
skip of this section names the variable.

| Suite | Commit | Result | Duration of the suite |
| --- | --- | --- | --- |
| `integration` | `876adfbd4` | `1 failed, 727 passed, 12 skipped, 14343 deselected, 4 errors in 465.12s` | 527.5 s |
| `smoke` | `1be136f8f` | `3 failed, 23 passed, 33 deselected in 423.44s` | 500.3 s |
| `saved-plan` | `1be136f8f` | `7 errors in 0.87s` | 193.6 s |
| `from-netbox` | `1be136f8f` | passed: plan of 1,687 operations, applied | 210.3 s |
| `v2-gate` | `1be136f8f` | passed | 224.1 s |

The script's own `summary` command counts the `integration` suite as 725 passed, 5 failed and 12 skipped,
because it counts each test that has an error as failed, and one test has both a skip and an error.

#### Suite `integration` (19:09:54 to 19:18:57 UTC, fresh stack)

The suite runs `pytest -m integration` with the settings that the script derives from the stack. It removes
`NETBOX_URL` and `NETBOX_TOKEN` on purpose, and it gives the three PostgreSQL settings the database of the
stack itself.

- 1 failed: `test_isolated_worker_handoff_integration.py::test_a_run_survives_worker_replacement_across_plan_verify_and_apply`,
  with `AdapterLoadError: the adapter netbox 1.0.0.dev0+gedbde6f4 cannot be loaded for the run:
  adapter-file-unavailable`.
    - Cause: the fixture registers a package with the source `netbox` straight into the store. In the
      database of the stack, bootstrap had registered the NetBox adapter file, so the configuration
      recorded that version. The test gives its worker another bucket prefix (`nightly-e2e`), which does
      not hold the object of the file. In a separate, empty database the same test fails with
      `adapter-version-not-recorded` (`1 failed, 2 errors in 5.84s`).
    - Kind: caused by this branch. With the code of `origin/feature/v3-develop` (an archive of the
      branch in the scratch directory, run with the virtual environment of the head, same PostgreSQL
      and bucket, empty database) the test passes: `1 passed, 2 errors in 5.34s`.
    - Fixed in `1be136f8f`: the fixture now names the source `infrahub`, whose adapter is in the Sync
      package (FR-022b), so the run loads no adapter file. The worker program of the test stands in for
      the extraction, so no source adapter is constructed. After the fix:
        - each of the three tests of the module, run alone in an empty database of its own: `1 passed`;
        - the module with the environment of the nightly script (database of the stack, prefix
          `nightly-e2e`): `1 passed, 2 errors in 5.19s`.
    - Before the commit: `uv run invoke format` (no change), `uv run invoke lint` (exit 0, the same 34
      warnings of the type checker as in `handoff.md`) and `uv run ruff check .` (`All checks passed!`).
- 2 errors in the same module (`test_a_separate_managed_sync_publishes_both_checkpoints_and_the_baseline`,
  `test_breaking_the_bundle_handoff_stops_the_apply_on_a_new_worker`):
  `ConfigurationNameInUseError: a configuration named 'from-netbox' already exists`, raised in the
  fixture. The three tests register the same configuration name in one database.
    - Kind: the base branch has it too. The run of the base code above gave the same two errors.
    - Not fixed.
- 2 errors in teardown (`test_infrahub_keyed_write_integration.py::test_an_update_omitting_an_hfid_component_writes_the_object_its_id_names`,
  `test_infrahub_lineage_integration.py::test_the_default_branch_permission_set_plans_and_applies_on_main`):
  the mutation `BranchDelete` answered `500` with `UNDEFINED_ERROR`.
    - Cause: the log of `infrahub-server` (Infrahub 1.11.9) shows `Unhandled exception occurred in
      resolvers`, with `PrefectHTTPStatusError: Client error '404 Not Found'` for a flow run of the task
      manager of Infrahub. The log also shows `Removed branch ... from the registry` for both branches.
    - Kind: set-up. The error is inside the Infrahub server of the stack. It did not occur in the second
      run of the same tests (section W). Not run on base.
- 12 skipped. Section W lists them.

#### Suite `smoke` (19:31:27 to 19:40:03 UTC, fresh stack)

`dev.start` stored `infrahub-token` and `netbox-token`, because the script sets
`INFRAHUB_SYNC_DEV_NETBOX_TOKEN`.

- 3 failed: the two tests of `test_config_lifecycle.py` of section T, and
  `test_netbox_package.py::test_validating_the_netbox_package_reads_no_source` with
  `KeyError: 'declared_content'` on the `version` of the registration response.
    - Kind: the base branch has it too (read, not run on base; section T). These are the three failures
      that `handoff.md` records as defect 6.
- The two other NetBox tests of section T passed here.
- No test skipped.

#### Suite `saved-plan` (19:40:34 to 19:44:03 UTC)

The suite ran `dev.destroy`, `netbox.seed` (the `seed` dataset, tier S, in `t031live-netbox`), `dev.start`,
the load of the schema snapshot `tests/data/nightly_schema`, and then
`pytest -m integration tests/integration/test_saved_plan_apply_integration.py`.

- 7 errors, 0 passed: every test of the module fails in the module fixture `live_plan` with
  `PluginLoadError: Could not resolve adapter class for spec 'netbox'. Tried dotted path, filesystem,
  entry point, and built-in resolution.`
- Cause: the test runs the plan in the test process (`get_potenda_from_instance`), which finds the source
  adapter `netbox` by its name through the plugin loader. On the head, the environment of the Sync package
  holds no module `infrahub_sync.adapters.netbox`, no module `infrahub_sync_netbox` and no `pynetbox`, and
  `adapters/netbox/pyproject.toml` declares no entry point.
- Kind: caused by this branch. On `origin/feature/v3-develop` the tree holds
  `infrahub_sync/adapters/netbox.py` and `pyproject.toml` requires `pynetbox`. The branch does not change
  the test. The test was not run on base.
- Not fixed. The test needs the NetBox adapter project and `pynetbox` on its import path, and a way to name
  the adapter class. That is a choice about how a run in the test process gets a source adapter, in a
  test of 1,408 lines.
- So the saved-plan family did not run on the head: no test of it reached NetBox or Infrahub.

#### Suite `from-netbox` (19:45:10 to 19:48:41 UTC)

The suite ran `dev.destroy`, `netbox.seed --dataset demo` (the pinned dump, commit `faeae5904a29...`,
SHA-256 `e9846c18...` verified by the task), `dev.start`, the schema snapshot, and then registered
`.netbox/from-netbox.local.yml`, created the branch `netbox-import`, and ran `plan` and `sync`.

- Passed.
- Plan run `20261129T1947-5ea73a9d`: `outcome: planned`, `operations: 1687`, `by_action: create=1687`,
  `left_out: 0`, `problems: 0`, `adapter: netbox 1.0.0.dev0+gedbde6f4 sha256=f419d394...`.
- Sync run `20261129T1947-b83af61b`: `outcome: applied`, `progress: 1687/1687 operations committed`, the
  same adapter line.
- The script compared the number of nodes of each kind on the branch with the plan, and found no
  difference.
- The count of 1,687 is the constant `EXPECTED_DEMO_OPERATIONS` of the script, which is the same on the
  base branch, and the number of the guide. The script checks it twice: the field `operations` of the
  `plan` command, and the sum of `by_kind` of `runs plan`. The source read of this run has
  `BuiltinTag:26`. Sections E, K and O of this file record 1,688 operations and, in section E, 27 tags,
  on a NetBox that other work used. Why that NetBox had one more tag is not known.

#### Suite `v2-gate` (19:52:10 to 19:55:54 UTC)

The suite ran `dev.destroy`, `netbox.seed --dataset demo`, `dev.start`, the schema snapshot, a `sync` with
`infrahub-sync==2.0.1` from PyPI on the branch `v2-gate`, then `configs convert --live-schema`,
`configs register` and `plan` with the head.

- Passed. The plan run `20261129T1955-27ade5d4` has the adapter line
  `netbox 1.0.0.dev0+gedbde6f4`.
- `gate-result.json`: `create` 0, `update` 0, `delete` 828, `left_out` 867, `problems` 11, no unexpected
  entry, 50 entries of `expected_left_out.yml` matched, 828 dependent records accepted, 828 deletes of
  accepted kinds, `plan_total` 828, `operations_listed` 828.
- The archived report of specification 006
  (`dev/specs/archive/006-v2-configuration-conversion/opsmill-implement-report.md`) records 829 deletes,
  867 records left out and 11 problems, with one expected delete of `IpamNamespace default`. Today
  `expected_deletes.yml` has no entry on either branch, and the plan holds 828 deletes. The gate was not
  run on base on this day.

### W. Tier 2: `tests.tests-integration` with the settings of the guide

The `integration` suite of section V selects the same tests as tier 2 (`pytest -m integration`). It differs
from the guide in one point: the guide ("Run the complete tier") asks for three separate databases, and
the script gives the database of the stack. So tier 2 also ran with the settings of the guide, on
`876adfbd4` with the fix of `1be136f8f` in the working tree, from 19:23:55 to 19:30:52 UTC:

- three empty databases created on the PostgreSQL of `t031live`, one for each of
  `APPLY_GUARD_TEST_POSTGRESQL_DSN`, `PRODUCT_STORE_TEST_POSTGRESQL_DSN` and
  `INFRAHUB_SYNC_STORAGE_INTEGRATION_DATABASE_URL`;
- the Infrahub, the Prefect and the bucket of the stack, with the values of step 2 of the guide;
- `NETBOX_URL` and `NETBOX_TOKEN` not set, as step 3 of the guide says;
- the same stack as the `integration` suite of section V, which had run on it 5 minutes before.

```bash
uv run --no-sync invoke tests.tests-integration     # with PYTEST_ADDOPTS for the report file and -rs
```

Result: `2 failed, 726 passed, 12 skipped, 14343 deselected, 2 errors in 413.38s (0:06:53)`.

- 2 failed in `test_managed_write_guard_live.py` (`test_two_live_apply_workers_serialize_on_one_configuration`,
  `test_two_live_sync_workers_serialize_extraction_and_planning`): `409 configuration-name-in-use` for
  `guard-live-apply` and `guard-live-sync`.
    - Kind: set-up. The run of section V had registered both names on the same stack at 19:15 UTC. Both
      tests passed in that first run.
- 2 errors: the two `ConfigurationNameInUseError` of the handoff module (section V; the base branch has
  them too).
- The handoff test that `1be136f8f` fixes passed.
- The two teardown errors of section V did not occur.

The eight families of the guide, over the two runs:

| Family | Ran | Result |
| --- | --- | --- |
| Infrahub destination | yes | passed; 2 teardown errors in the first run (section V) |
| Apply guard | yes | passed (35 tests, and 4 of the managed write guard) |
| Saved-plan apply | no in tier 2; the `saved-plan` suite ran it | 7 errors (section V) |
| Remote run | no in tier 2; run apart | 1 failed, on base code too (section X) |
| Durable store | yes | storage: 4 passed; handoff: 1 passed after the fix, 2 errors |
| Live stack | yes | 4 passed on the fresh stack; 2 failed in the second run on the same stack |
| Prefect idempotency | yes | 1 passed |
| Product store on PostgreSQL | yes | passed |

The 12 skipped tests are the same in both runs:

- 7 tests of `test_saved_plan_apply_integration.py`: `NETBOX_URL` and `NETBOX_TOKEN` are not set. The guide
  and the script leave them out on purpose, because this family needs a fresh Infrahub.
- 1 test of `test_remote_run_live.py`: the deployment `infrahub-sync/run` is not served.
- 2 tests of `test_infrahub_lineage_integration.py`: `INFRAHUB_SYNC_LINEAGE_REPOSITORY_LOCATION` is not
  set. It must name a Git location that the Infrahub server can clone. These two tests did not run on
  this day.
- 1 test of `test_infrahub_lineage_integration.py`: `INFRAHUB_SYNC_LINEAGE_WRITE_DEFAULT_BRANCH=1` is
  not set.
- 1 test of `tests/dev_stack/smoke/test_resume_interrupted_apply.py`, which has the `integration` mark:
  `INFRAHUB_SYNC_RESUME_CHECK_CONFIG` is not set.

### X. Three skipped checks, run apart

On `1be136f8f`, each through the wrapper.

- The resume of an interrupted apply, on the stack that the `from-netbox` suite left (NetBox `demo`, the
  registered configuration `20261129T1947-0ceab8be@1`):

    ```bash
    INFRAHUB_SYNC_RESUME_CHECK_CONFIG=20261129T1947-0ceab8be@1 INFRAHUB_SYNC_SMOKE_STACK=dev \
      uv run --no-sync pytest -m integration tests/dev_stack/smoke/test_resume_interrupted_apply.py
    ```

  `1 passed in 141.39s`. The test killed the container `t031live-sync-worker-1` during the apply. `runs
  show` of the run `20261129T1949-f07d8497` prints `resume 1: admin ... after 499 succeeded, wrote 1187
  operations`, `progress: 1687/1687 operations committed` and the adapter line
  `netbox 1.0.0.dev0+gedbde6f4`. The plan that followed on the same branch
  (`20261129T1951-11b11ea8`) has the outcome `no-change`.
- The default-branch lineage test, on the stack of the remote run below, after it:
  `INFRAHUB_SYNC_LINEAGE_WRITE_DEFAULT_BRANCH=1 ... pytest -m integration
  tests/integration/test_infrahub_lineage_integration.py` gave `14 passed, 2 skipped in 61.45s`. The two
  skipped tests are the two that need a Git location.
- The remote run, on a stack started for it with `dev.destroy` and `dev.infrahub`, with the schema
  `examples/prefect_remote_run/schemas/infra_device.yml` loaded into an Infrahub with no device, and
  `python -m infrahub_sync.orchestration.serve` started on the host from the worktree with
  `INFRAHUB_SYNC_CONFIG_DIRECTORY` set to `examples/custom_adapter`:
    - `tests/integration/test_remote_run_live.py`: `1 failed in 8.73s`, with
      `AssertionError: no bridged infrahub_sync log lines for run ...: []`.
    - The flow run ended `Completed`. Its log holds the line that the test expects next:
      `finished: status=planned changed=True summary=create:5,update:0,delete:0`. Read from the Prefect
      API after the test, the flow run has three log records, and none starts with `infrahub_sync`. At
      the moment of the assertion the API returned no record.
    - Kind: the base branch has it too. The same test with the code of `origin/feature/v3-develop`,
      served from the archive of the branch with the virtual environment of the head, against the same
      stack, failed with the same assertion
      (`1 failed in 8.65s`), and its flow run logged the same summary line.
    - So the plan of the direct Prefect flow, with the source class that `examples/custom_adapter`
      names, gave the expected five creates on the head. The test does not pass on either branch.

### Y. The unit tier and the Python 3.10 legs on the commit of the fix

On `1be136f8f`, after the teardown, with no Docker container running:

- `uv run --no-sync invoke tests.tests-unit` (20:04:53 to 20:09:01 UTC):
  `2 failed, 14100 passed, 5 skipped, 2 xfailed in 246.13s`. The two failed tests are the two redaction
  tests that `handoff.md` names under "State of this computer". The totals equal those that `handoff.md`
  records for `50c23d230`.
- `uv run --no-sync invoke tests.check-310` (20:09:15 to 20:14:11 UTC):
  `check-310 passed all three Python 3.10 legs`. The tests with the `dev` and `prefect` extras gave
  `9703 passed, 115 skipped, 2 xfailed`, and the tests of the base install gave
  `9400 passed, 162 skipped, 2 xfailed`.

### Z. Tier 3 again: the variable removed only for the command that starts the stack

On `9abdcbb12` (the fix `1be136f8f` and the records), from 20:19:44 to 20:48:07 UTC, in the same two
projects, built again for this section. The session that led the work asked for the smallest possible
difference from the script. A second script in the scratch directory wraps the `run` function of the nightly
script and removes `INFRAHUB_SYNC_S3_ENDPOINT_URL` only from the environment of a command that names
`dev.start`. Every other command, and every test process, gets the environment that the script builds. The
script printed the removal once for each start of the stack.

| Suite | Result | Duration of the suite | Difference from section V |
| --- | --- | --- | --- |
| `integration` | `728 passed, 12 skipped, 14343 deselected, 2 errors in 487.57s` | 558.1 s | the fixed test passes; no teardown error |
| `smoke` | `6 failed, 20 passed, 33 deselected in 445.55s` | 522.0 s | three more failures |
| `saved-plan` | `7 errors in 4.13s` | 198.4 s | none |
| `from-netbox` | passed | 206.7 s | none |
| `v2-gate` | passed | 212.5 s | none |

- `integration`: this is also the first run of the whole suite on a commit that holds `1be136f8f`. The 2
  errors are the two `ConfigurationNameInUseError` of section V. The 12 skipped tests are the 12 of
  section W.
- `smoke`: the three failures of section V, and three more:
  `test_schema_drift.py::test_an_apply_refuses_a_plan_whose_destination_schema_changed`,
  `test_service_api.py::test_service_plan_and_apply_lifecycle` and
  `test_prefect_surface.py::test_service_flow_runs_execute_and_complete`.
    - Cause: `test_scheduled_run.py`, which passed, recreates `sync-api` and `sync-worker` with Docker
      Compose from the test process. That process has the variable, so the recreated containers got
      `INFRAHUB_SYNC_S3_ENDPOINT_URL=http://127.0.0.1:9010` (read with `docker inspect` after the
      suite). The three tests ran after it. Their plan runs failed in the worker with
      `EndpointConnectionError: Could not connect to the endpoint URL: "http://127.0.0.1:9010/..."`.
    - Kind: the base branch has it too (read, not run on base). It is a second effect of the defect of
      section U: the environment that the script builds is also the environment of the smoke tests.
      The branch does not change `test_scheduled_run.py`.
    - In section V and in tier 1 the test process did not have the variable, and these three tests
      passed.
- `saved-plan`: the same seven errors as in section V.
- `from-netbox`: passed. The script accepts only a plan of 1,687 operations, an applied sync and equal
  node counts. The run identifiers of this second pass were not kept.
- `v2-gate`: passed, run `20261129T2047-14e0db22`, with the same counts as in section V (`delete` 828,
  `left_out` 867, `problems` 11, no unexpected entry).
- After each suite the running containers were listed: each was of `t031live` or `t031live-netbox`.
- No test process failed or skipped in section V because the variable was absent: the integration,
  saved-plan, `from-netbox` and `v2-gate` results are the same in both forms, apart from the fix and the
  two teardown errors.

### Failures of the sixth run, by kind

| Failure | Where | Kind | Fixed |
| --- | --- | --- | --- |
| The handoff test registered a NetBox source with no adapter file | `integration` suite, tier 2 | this branch | yes, `1be136f8f` |
| The saved-plan tests find no `netbox` adapter in the test process (7 tests) | `saved-plan` suite | this branch | no |
| The nightly script gives the Sync containers the host address of the object store | every suite of the script | base branch too | no |
| The smoke tests recreate the Sync containers with that address; 3 later tests fail | `smoke` suite of section Z | base branch too (read) | no |
| Two handoff tests register a configuration name that exists (2 tests) | `integration` suite, tier 2 | base branch too | no |
| The registration response holds no `declared_content` (3 tests) | tier 1, `smoke` suite | base branch too (read) | no |
| The remote-run test finds no bridged log line (1 test) | run apart | base branch too | no |
| `netbox-token` is not stored after `dev.infrahub` alone (3 tests) | tier 1 | set-up | not applicable |
| Infrahub answers `500` to `BranchDelete` (2 teardown errors, first run only) | `integration` suite | set-up | not applicable |
| Two live write-guard tests find their names registered (2 tests) | tier 2, second run on one stack | set-up | not applicable |

### State left by the sixth run

The projects, the image, the guard container and the state in the worktree were removed twice: after
section X (`netbox.destroy` at 20:03 UTC, `dev.destroy` at 20:04 UTC), and after section Z (both at
20:48 UTC). For section Z the agent created `development/netbox/netbox.local.env` and the guard container
again. The lines below were observed after the first teardown, and observed again after the second one,
except where a line names a section.

- Removed with `netbox.destroy` and `dev.destroy`, through the wrapper: the projects `t031live-netbox` and
  `t031live`, with their containers, volumes and networks. The three test databases were in the
  PostgreSQL volume of `t031live`.
- Removed: the image `infrahub-sync:t031live`; the container `t031live-volume-guard`.
- No container, volume, network or image has `t031live` in its name.
- The nine volumes of the baseline exist, each with the same `CreatedAt` as before the run: the eight
  volumes `infrahub-sync-dev_*` (`2026-11-26T15:33:58+01:00`) and
  `infrahub-sync-netbox_netbox-postgres-data` (`2026-11-19T22:37:34+01:00`).
- The worker networks equal the baseline: `infrahub-sync-dev-sync-worker-1` is on
  `infrahub-sync-dev_default` only, and `sync-a6-sync-worker-1` on `sync-a6_default` only.
- No container runs. The containers of `hivemind`, `hivemind-rc2-auth`, `hivemind-rc2-local`,
  `hivemind-rc2-s3`, `infrahub-sync-dev`, `infrahub-sync-netbox` and `sync-a6` are in the state `exited`,
  as before the run.
- Kept: the images `infrahub-sync-lock-check:3.0.0a6` (`60197cad73d7`) and `infrahub-sync:dev`
  (`09591ac7e864`, of another session, same ID as before the run).
- Removed from the worktree: `development/netbox/netbox.local.env`, `.netbox/`, `.dev/nightly-e2e/`,
  `.infrahub-sync-cache/custom-example/`, which the remote run created, and the three directories that
  the unit tests of section Y created under `.infrahub-sync-cache/from-netbox/`. The 42 older
  directories there were not touched.
- `.dev/evidence/` existed before the run with 17 files of 2026-11-26. The smoke suites wrote the same 17
  file names. The files of 2026-11-26 were copied before the run and copied back after it.
- `git status` showed no untracked file. Its only changed files were the two files that record this
  run, before their commit.
- Written to services outside this computer: nothing. The run downloaded the NetBox demo dump from
  GitHub and `infrahub-sync==2.0.1` with `pynetbox` from PyPI, and read the list of workflow runs with
  `gh run list`.
- The logs and reports of the run are in the scratch directory of the session, which is not durable.

## Seventh run, 2026-11-30: the saved-plan integration tests through the Sync API (T112)

Run on 2026-11-30 from about 08:00 to 08:20 UTC, on macOS arm64 with OrbStack (Docker 29.8.2) and Python
3.13.5, by one agent. The head was `b19f513fb`; the rewritten test module was in the working tree and became
`590c02ae3`. What this part states was observed by that agent, unless a line says "read".

The seven saved-plan integration tests ended in their fixture since the source adapters left the Sync
package (sixth run, section V). The product owner decided on 2026-11-29 that a run finds its source
adapter in the registry, so the test process must not find `netbox` by its name.

### Why the apply does not stay in the test process

The first design kept the seven tests: a registered run makes the plan, and the test process applies it
with the destination adapter only. A check before any stack showed that it cannot work:

- The Sync API returns no plan files. `GET /runs/{id}/plan` and the public artifact `saved-plan-review`
  hold a review document: the checksum, the summary and the operations as JSON. An apply reads the files
  of the plan directory and checks the checksum over their bytes (`PlanApplier.apply_plan`,
  `read_plan_artifact_bytes`). Those files are only in the internal checkpoint `run-bundle-v1-plan` of
  the product store (`infrahub_sync/service/checkpoints.py`). Read from the code.
- An apply refuses a plan that records another destination address than its own. The worker names
  Infrahub `http://infrahub-server:8000`; the test process reaches it at `http://127.0.0.1:8000`. The
  product function `destination_binding_failure`, called with a manifest that records the first address,
  accepted `http://infrahub-server:8000` and refused `http://127.0.0.1:8000` and `http://localhost:8000`
  ("expected url 'http://infrahub-server:8000' ... found url 'http://127.0.0.1:8000'"). Neither
  `infrahub-server` nor `host.docker.internal` resolves on this computer outside a container.

So the plan and the apply both run in the worker, and the test reads the plan through the Sync API and
the destination with the Infrahub SDK.

### Set-up and isolation of the seventh run

The same as in the sixth run: the projects `t031live` and `t031live-netbox`, the image
`infrahub-sync:t031live`, the wrapper script that sets `COMPOSE_PROJECT_NAME` and `SYNC_IMAGE`,
`development/netbox/netbox.local.env` for the NetBox project, and the guard container, created again
before the first start.

- Before the first start: no container ran, the six ports were free, and the nine volumes of the
  baseline had their baseline creation time.
- The running containers were listed after each start of runs 1, 2 and 5, and after the suite of run
  4: the ones that published 8001, 8000 and 8082 were of `t031live` or `t031live-netbox`, and no
  container of another project ran.
- `netbox.seed` loaded the `seed` dataset, tier S, once at the start, and once more inside the suite
  below. It connected the stopped container `infrahub-sync-dev-sync-worker-1` to `t031live-netbox_default`,
  as in the sixth run; `netbox.destroy` disconnected it at the end.
- Each run of the module had a new development stack (`dev.destroy`, `dev.start --preset infrahub`) with
  the schema snapshot `tests/data/nightly_schema`, because the module needs a new destination each time.
- Each of the four starts printed that it stored the credentials `infrahub-token` and `netbox-token`.
  The log of bootstrap was not read in this run; each plan and apply run shows the adapter line of the
  registered NetBox file (section AA).

### AA. Five runs of the module

| Run | How | Result |
| --- | --- | --- |
| 1 | new stack; `pytest -m integration` on the module with the environment of the nightly script | `1 failed, 2 passed in 57.93s` |
| 2 | new stack; the same, after one assertion of the new test was corrected | `3 passed in 58.13s` |
| 3 | the same destination as run 2, with no reset | `3 errors in 20.22s` |
| 4 | the suite `saved-plan` of the nightly script, with the variable removed for `dev.start` only (08:12:22 to 08:16:24 UTC) | `3 passed in 51.31s` |
| 5 | new stack with `dev.infrahub`; the commands and the six variables of step 4 of "Run the complete tier" of the testing guide | `3 passed in 66.11s` |

- Run 1: the failure was in the new test, not in the product. The test expected that the run reports, for
  each kind, as many committed operations as the plan holds creates and updates. The run reported
  `BuiltinTag: committed 2`, and the plan holds one create and one delete of that kind: the run counts
  each operation that the apply passed, a recorded delete included (`progress: 17/17 operations
  committed`, with one delete). The test now requires at least the creates and updates of each kind, no
  uncertain and no unreached operation, and reads from the destination what was written. This was an
  assertion that the rewrite added on the same day; no assertion of the earlier module was changed to
  pass.
- Run 3 is the documented limit of the module: on a destination that an earlier run changed, the fixture
  ends with `LivePlanPreconditionError` and names the operation that it wanted.
- Run 5 shows that `dev.infrahub`, started after `netbox.seed`, stores `netbox-token` and connects the
  worker to NetBox with no other setting.

What the runs showed about the product, read with the CLI after run 2:

- Seed run `20261130T0810-0d50adb3`: `applied`.
- Plan and apply run `20261130T0810-7b03b2b3`: `operations: 17`, `by_action: create=15, delete=1,
  update=1`, `by_kind: BuiltinTag=2, DcimDevice=14, LocationSite=1`, `1 delete operation(s) are recorded
  and NONE will be executed by apply`; then `phase: applied`, `progress: 17/17 operations committed`, and
  the adapter line `netbox 1.0.0.dev0+gedbde6f4 sha256=f419d394...`.
- The plan after the apply, run `20261130T0811-19862131`: `operations: 1`, `by_action: delete=1`.
- A second apply of an applied run (asked after run 1, for run `20261130T0807-af272276`): refused with
  `409` and the code `run-execution-conflict`. That is why the test reads convergence from a second plan.

### AB. What the module checks now, and what it lost

Three tests, on the same slice and with the same preconditions of the fixture as before (a plain create,
an update, a delete, reference-bearing device creates with both cardinalities, and a referenced peer that
the plan does not create):

- the apply commits every create and every update, and the object of the recorded delete still exists;
- after the apply, each written operation resolves to exactly one destination object, and a new plan of
  the same configuration version holds no create and no update (SC-002, in another form);
- the peer sets at the destination equal the references of the plan (SC-008).

Removed, because each instrument patched code that now runs in the worker's container:

- SC-001: an apply calls no extraction and no comparison;
- SC-003: a crash before or after the write of one chosen operation leaves the destination convergent
  after a new apply (three cases);
- the record of the query that the peer resolver sends (part of SC-008). The fixture still requires a
  peer that only a destination query can find, and the peer sets match for it.

Removed as well: the ambiguous-peer test (SC-016). Before, it skipped on this slice for a reason in the
schema; it never ran in this work.

SC-002 also changed what it proves: the module no longer applies the same NetBox plan a second time,
because the Sync API refuses it. It reads convergence from a second plan.

`handoff.md` records the five as gaps 21 to 25.

After the five runs, two address variables that no run had set
(`INFRAHUB_SYNC_SAVED_PLAN_NETBOX_URL`, `INFRAHUB_SYNC_SAVED_PLAN_INFRAHUB_URL`) were removed from the
module (`142dc6d35`). The package then always names the two
worker addresses that every run above used. The module was not run on a stack again after that removal;
its function that builds the package was called offline and gave the same two addresses.

### Checks on the commit of the rewrite

On the working tree that became `590c02ae3`:

- `uv run invoke format`, `uv run invoke lint` and `uv run ruff check .` exited with 0; the type checker
  printed the same 34 warnings.
- `tests/test_live_fixture_preconditions.py`, which imports two functions of the module: `9 passed`.
- `uv run invoke tests.tests-unit`: `2 failed, 14097 passed, 5 skipped, 2 xfailed`; the two failed tests
  are the two redaction tests that `handoff.md` names under "State of this computer".
- `uv run invoke tests.check-310`: the three legs passed, with 9,700 passed and then 9,400 passed.

### State left by the seventh run

Observed after the teardown (`netbox.destroy` and `dev.destroy` at 08:19 UTC):

- Removed: the projects `t031live-netbox` and `t031live` with their containers, volumes and networks; the
  image `infrahub-sync:t031live`; the guard container; `development/netbox/netbox.local.env`, `.netbox/`
  and `.dev/nightly-e2e/`; the three directories that the unit tests created under
  `.infrahub-sync-cache/from-netbox/`.
- No container, volume, network or image has `t031live` in its name, and no container runs.
- The nine volumes of the baseline exist with the same `CreatedAt` as before the sixth run.
- The worker networks equal the baseline: `infrahub-sync-dev-sync-worker-1` is on
  `infrahub-sync-dev_default` only.
- Kept: `infrahub-sync-lock-check:3.0.0a6` (`60197cad73d7`) and `infrahub-sync:dev` (`09591ac7e864`, same ID
  as before).
- `.dev/evidence/` was not written by this run.
- Written to services outside this computer: nothing.
- The logs of the run are in the scratch directory of the session, which is not durable.

## Phase 11, 2026-12-01: quickstart scenarios 3 to 6 and 8 (T172)

Run from 10:11 to 10:43 UTC on 2026-12-01, on commit `5c3c42bca` of branch `031-registered-adapters`. The
last commit that changes `infrahub_sync/` is `4e934d2ee`, and `git status --short` was empty before and
after the run. The development Compose file mounts the checkout's `infrahub_sync/`, so the code that ran is
the code of that commit.

Summary: most steps passed. One product defect blocks `adapters list` and `adapters show` on PostgreSQL
(see "Defect found by this run"). Several steps could not run here: they need an OpsMill release tag, a
GitHub run, an earlier release, or the release Compose file. T172 stays open.

### Set-up of the Phase 11 run

- Image: `t172-sync:local`, ID `sha256:edd03605694e...`, built with
  `docker build -t t172-sync:local -f development/Dockerfile .` from the worktree. The installed Sync
  distribution reports `3.0.0a6`.
- Compose project `t172-quickstart`, profiles `sync` and `infrahub`, started with `docker compose -p
  t172-quickstart -f development/docker-compose.yml -f <scratch>/override.yml --profile sync --profile
  infrahub up -d --no-build --wait`. The variables were given in the environment of each command, not in
  `development/.env`: `SYNC_IMAGE=t172-sync:local`, `STORAGE_POSTGRES_PORT=55440`, `MINIO_PORT=59010`,
  `PREFECT_PORT=54230`, `SYNC_API_PORT=58001`, `PACKAGE_INDEX_PORT=58443`, `INFRAHUB_PORT=58000`, and
  `INFRAHUB_SYNC_CA_CERTIFICATES=<scratch>/ca`. The `infrahub` profile is there because a plan needs a
  destination; the destination is the Infrahub of this project (`http://infrahub-server:8000`).
- Before the start, `docker compose config` resolved to the project `t172-quickstart`, with no
  `container_name`, no external volume or network, no service on `infrahub-sync:dev`, and host ports on
  `127.0.0.1` only. The host ports were free; only the project `hivemind` ran.
- The override file, outside the repository:
  - makes the project network `default` internal (no route out) and adds a network `egress` that only
    `prefect-server`, `sync-api` and `sync-worker` join, so step 3.7 can close the outbound network by
    disconnecting them from `egress`, with no recreate;
  - mounts a records file, read-only, at `/srv/t172-records/records.json` in `sync-worker` (two records
    under `tags`);
  - adds a helper service `t172-helper` of the same project, on the image `t172-sync:local`: HTTPS on
    port 8443 with a certificate for the name `t172-helper` from a test authority, which the Sync services
    trust through `INFRAHUB_SYNC_CA_CERTIFICATES`. It serves a static package index under `/simple/` and
    `/files/` (the wheels `marker-lib` 1.0.0, with the SHA-256 that the lock of the marker project
    records, and `slow-lib` 1.0.0) and Git repositories through `git http-backend`, behind Basic
    authentication with a throwaway test token.
- The CLI ran on the host with `INFRAHUB_SYNC_API_URL=http://127.0.0.1:58001` and
  `INFRAHUB_SYNC_API_TOKEN=<redacted>` (the development token of `admin`). The stored credential
  `infrahub-token` holds the initial admin token of the Infrahub of the project, created with
  `credentials create infrahub-token --token-stdin`.
- Test adapter files, built with `infrahub-sync adapters build`: `sample` 1.0.0 (`0fb333c5...87f3`) and
  1.1.0 (`0f998687...b1ad`). Version 1.1.0 no longer allows the setting `encoding`. Copies of the 1.1.0
  project with the versions 1.2.0 to 1.11.0 were made in the scratch directory for scenarios 4 and 5.
- Three configurations name `sample` and write `BuiltinTag` to the Infrahub of the project: `t172-a`,
  `t172-b` and `t172-c`. `t172-c` also sets `encoding: "utf-8"`. `t172-a` has a version 2.

### Defect found by this run

`adapters list` and `adapters show <name>` answer `503 service-unavailable` on a new stack on PostgreSQL.
The log of `sync-api` shows `Sync API request failed: ProductStoreProviderError` for `GET /api/adapters` and
`GET /api/adapters/netbox`. The same call in the `sync-api` container gives the cause:

```text
psycopg.errors.InvalidColumnReference: for SELECT DISTINCT, ORDER BY expressions must appear in select list
LINE 1: ...TINCT adapter_name FROM adapter_versions ORDER BY adapter_na...
```

`read_adapter_names` in `infrahub_sync/product_store/adapter_installs.py` (line 566) adds
`ORDER BY adapter_name` with a collation to `SELECT DISTINCT adapter_name`. PostgreSQL refuses the
expression with a collation because it is not in the select list. `adapters history`, `adapters install`,
`adapters activate`, `adapters remove` and `adapters build-status` were not affected. The defect was
reported to the orchestrator during the run and was not fixed by this run. Each step below that needs
`adapters list` or `adapters show` records it.

### Scenario 3: an adapter fix without a Sync release (SC-001, SC-004, SC-011)

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 3.1 | `docker inspect` of `sync-api`, `sync-worker`, `prefect-server` | image `sha256:edd03605694e...` for the three; started 10:15:57, 10:15:57 and 10:15:48 UTC; restart count 0 | passed (US1) |
| 3.2 | `adapters install --file sample-1.0.0-py3-any.adapter.zip --reason "quickstart" --yes` | `version: 1.0.0`, `previous_version: <none>`; without `--yes` and without a terminal the command stops and asks for `--yes` | passed (US1) |
| 3.3 | `configs register` of `t172-a`, `t172-b`, `t172-c`; `configs version t172-a`; `schedules create --name t172-sched --config t172-a --version 1 --cron "* * * * *"`, then `schedules pause` | each version `validated_with: sample 1.0.0`; `t172-a` `registry_version: 2` | passed (US1) |
| 3.4 | `adapters install --file sample-1.1.0-py3-any.adapter.zip --reason "quickstart" --check` | `check: true`, `history_id: <none>`, `not_valid: t172-c (...): versions 1 (latest)`, finding `undeclared-setting: /configuration/source/settings/encoding`, `validated: 3`, `not_valid: 1`, and the warning. `configs show`, `configs versions` and `schedules show`, saved before and after: identical. `adapters history sample` shows only the install of 1.0.0. `adapters show sample`: `503 service-unavailable` | failed: the check passed (FR-055); `adapters show` fails with the defect above |
| 3.5 | the same without `--check`, with `--yes` | `version: 1.1.0`, `previous_version: 1.0.0`, the same configuration and finding listed; `adapters history sample` shows `install 1.1.0 before 1.0.0 admin file kept 1 not valid quickstart` | passed (US1, FR-021) |
| 3.6 | `plan --config t172-a --version 2`; `plan --config t172-c --version 1`; `schedules resume`, wait for the start, `schedules pause` | `t172-a` v2: run `20261201T1020-850b6a95` `planned`, `adapter: sample 1.1.0 sha256=0f998687...b1ad`. `t172-c` v1: run `20261201T1020-2aa343b7` `plan-failed`, `source_read: state=not_started`, `destination_read: state=not_started`; the run resource holds `reason: adapter-version-not-validated` and the CLI prints the failure type `adapter_unavailable` with a hint that names `configs version` and `schedules change`. Scheduled run `20261201T1022-647c1cda`: `sync`, `applied`, `adapter: sample 1.1.0 sha256=0f998687...b1ad` | passed (SC-004, SC-014). The CLI does not print the code `adapter-version-not-validated` for a run; only the JSON of the run resource holds it |
| 3.8 | `docker inspect` of the three services, at 10:22:12 UTC, before step 3.7 | the same image ID, the same start times, restart count 0 | passed (US1) |
| 3.7 | substitute, see below: `docker network disconnect t172-quickstart_egress` for `sync-api`, `sync-worker` and `prefect-server`; then `adapters activate sample 1.0.0 --reason "quickstart" --yes` and `plan --config t172-a --version 2`, both run inside the `sync-api` container | from `sync-worker`: `pypi.org` and `github.com` do not resolve, `1.1.1.1:443` gives `Network is unreachable`; from `sync-api`: unreachable. Activation: `version: 1.0.0`, `previous_version: 1.1.0`; history `activate 1.0.0 before 1.1.0 admin file kept 0 not valid quickstart`. Plan `20261201T1022-5b9980a4`: `planned`, `adapter: sample 1.0.0 sha256=0fb333c5...87f3`. The three services were connected to `egress` again; the image ID, start times and restart count were unchanged | passed with a substitute (SC-011) |

Substitute for step 3.7: the scenario says "close the outbound network of the stack". Here the three Sync
services that have a route out were disconnected from the network `egress` of this project. Every other
service of the project is only on the internal network. The host port of `sync-api` closes with
`egress`, so the CLI ran inside the `sync-api` container (`docker exec ... infrahub-sync`, with
`INFRAHUB_SYNC_API_URL=http://127.0.0.1:8000`). No other Compose project was touched.

Step 3.8 was run before step 3.7, because step 3.7 changes the networks of the services.

### Scenario 4: an install from a source (SC-010, SC-012, SC-013, SC-016)

The package index setting was the public Python Package Index at the start
(`adapters package-index show`: `address: https://pypi.org/simple/`).

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 4.1 | `adapters install <scratch>/projects/sample-1.2.0 --reason "quickstart" --yes` | build job `build-e732fa4ece144e29bd65a33f0b0b96eb`: the CLI printed `state: waiting` then `state: built`, 3 seconds in all; the worker log shows the flow `Build adapter file` and `ended built`. `version: 1.2.0` active, `previous_version: 1.0.0`. The next plan, `20261201T1024-45df057b`, printed `adapter: sample 1.2.0 sha256=c074daed...025d07b` | passed (SC-010). The state `building` was not seen by the CLI, because the build took under a second |
| 4.2 | the same with a copy of the project without `uv.lock` | exit 1, `error: the project has no uv.lock`, `hint: run uv lock ...`; the log of `sync-api` holds no `POST /api/adapters` for that time | passed (US3) |
| 4.3 | the same with a copy whose `uv.lock` takes `localdep` from `../localdep` (`source = { directory = "../localdep" }`) | `status: 422`, `code: adapter-source-local-path`, `library: localdep`, message "the uv.lock takes a library from a local path, a Git repository or an address; publish the library to the package index, and lock the project again" | passed (US3). The message names the package index in general, not its address |
| 4.4 | `adapters install tests/fixtures/adapter_projects/marker --reason "quickstart" --yes` | three tries failed, all with PyPI as main index and the helper index as an additional index (the second `adapters package-index set` was refused because the address was already an additional index, so nothing changed before the third try): `failed`, `adapter-library-no-wheel` for `marker-lib 1.0.0`; the helper received no request for the wheel. With the helper index as main index (`adapters package-index set https://t172-helper:8443/simple/`): `built`, `marker 1.0.0` active (`11090cc0...58067`); the helper served `/simple/marker-lib/` and the wheel. `find / -xdev -name "MARKER-*"` in `sync-worker` and in `sync-api`: 0 files; none in the scratch directory or the fixture | passed (SC-012) |
| 4.5 | `adapters sources create test --address https://t172-helper:8443/adapters.git --token-stdin`, then `adapters install --source test --ref sample-1.3.0 --directory adapters/sample --reason "quickstart" --yes` | `token_set: true`; build `built`, `sample 1.3.0` active. History: `install 1.3.0 before 1.2.0 admin adapter-source test sample-1.3.0 adapters/sample 79cdccc586580af35edcf7e0ffe2d90120b2b349`, the commit of the tag. Search for the plain token and for two Base64 forms of it (the token alone, and with an assumed user name) in the logs of every container of the project except the helper, in a data dump of the databases `infrahub_sync` and `prefect`, and in the saved outputs: not found in 21 places, at 10:26 and again at 10:42 UTC. The objects of the bucket were not searched | passed with a substitute (SC-013, adapter source token only) |
| 4.6 | `adapters install --source test --ref sample-1.4.0 --directory adapters/sample --reason "quickstart" --check` | `check: true`, `sha256: <none>`, `history_id: <none>`, `libraries not checked: --check reads only the declaration`, the warning; the answer of the same command with `--json` holds the build job, `check: true` and the state `built`, and `adapters build-status` of that job prints the state `built`. No `1.4.0` row in `adapter_versions`, no object under `adapters/sample/1.4.0` in the bucket, no history entry | passed (FR-055). The state of a check job reads `built` although no file was built |
| 4.7 | `adapters package-index set --none`, then `adapters install <scratch>/projects/sample-1.5.0` and `adapters install --source test ...` | both `422`, `code: adapter-source-builds-disabled`; the message names `infrahub-sync adapters build` and `infrahub-sync adapters install --file` | passed (US3) |
| 4.8, directory | `adapters install <scratch>/projects/netbox` (a copy of `sample` whose declaration names `netbox`) | `422`, `code: adapter-name-reserved`, `name: netbox` | passed (SC-016) |
| 4.8, fork at a commit | `adapters install --source test --ref dbb5cbe9d7c5abe285e0b73524debd6e58d13afe --directory adapters/netbox` | build job `failed`, `code: adapter-name-reserved` | passed with a substitute (SC-016) |
| 4.8, OpsMill at a commit; accepted case at a release tag | - | - | not run: `origin/feature/v3-develop` holds no `adapters/` directory, and none of the 29 tags of the local repository does (`git ls-tree <tag> adapters/`). `git ls-remote --tags` lists 29 tags on GitHub; 28 point to the same objects as the local tags, and `2.0.1` points to another object, which was not checked. The branch of this work is not on GitHub (SC-001, SC-016, FR-020) |
| 4.9 | - | - | not run: needs an OpsMill release tag of `ipfabricsync` (FR-082) |
| 4.10 | `adapters install <scratch>/projects/slowproj --no-wait` (a project `slow` whose lock takes `slow-lib` from the helper index, which waits 90 seconds before it sends that wheel), then `docker compose stop sync-worker` | the polling loop of this run had no job identifier (a mistake of the query), so the worker was stopped at 10:29:16 UTC without a reading of the state first. At 10:29:21 the database showed the job `building`, with `started_at` 10:28:23 and a worker recorded, so it was `building` when the worker stopped; at 10:29:43 it ended `failed` with `adapter-build-worker-lost`. After `start sync-worker`, `adapters build-status` still prints `failed`, `adapter-build-worker-lost`, "No other worker takes it; send the install again", and `ended_at` did not change | passed (FR-074) |

Substitute for steps 4.5 and 4.8: the adapter source is the helper's repository
`https://t172-helper:8443/adapters.git`, not a repository on a Git host. Its token is a throwaway test
value. The fork case uses that repository, which is not `https://github.com/opsmill/infrahub-sync`.

Observed in addition, at step 4.4: with PyPI as main index and the test index as an additional index, a
lock entry that names `https://pypi.org/simple` is read from PyPI only, with no fallback to the
additional index. That matches the rule in `infrahub_sync/adapter_files/worker_download.py` ("the index
that its `uv.lock` entry names, when that address is the main index or an additional index of the
setting"), so it was a set-up mistake of this run, not a defect.

### Scenario 5: removal and kept files (US4)

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 5.1 | `adapters remove sample 1.3.0 --reason "quickstart" --yes` (1.3.0 active) | `409`, `code: adapter-version-active`; the message names `infrahub-sync adapters activate` and `infrahub-sync adapters install` | passed (US4) |
| 5.2 | `adapters remove sample 1.1.0 ...`, then `adapters activate sample 1.1.0 ...` | `state: removed`; the activation: `code: adapter-version-not-kept`. The history keeps `install 1.1.0 ... removed ...` and `activate 1.0.0 before 1.1.0`. `runs show` of `20261201T1020-850b6a95` and `20261201T1022-647c1cda` still print `adapter: sample 1.1.0 sha256=0f998687...b1ad` | passed (US4, FR-021) |
| 5.3 | `adapters activate sample 1.0.0`, then install the directories of 1.4.0 to 1.10.0 in a row | after each install the five most recent installs were kept and every older version was `removed`; the earlier active version 1.0.0 was removed at the install of 1.6.0, because each install makes the new version active. After 1.10.0: kept 1.6.0 to 1.10.0; the bucket holds objects for those five only. Then `activate sample 1.6.0` and install 1.11.0: 1.6.0 was removed, kept 1.7.0 to 1.11.0 | partly run: at most six files are kept (FR-058), but the case "the active version is older than the five most recent" cannot be made with installs, since each install changes the active version (FR-058) |
| 5.4 | `adapters remove aci 1.0.0.dev0+ga2937cbb --reason "quickstart" --yes` | `409`, `code: adapter-version-active`: the image version is the only version of `aci` and is active, and another version of a reserved name can be installed only from an OpsMill release tag | not run: needs an OpsMill release tag (US4) |

### Scenario 6: refusals (SC-005, SC-006, SC-014, SC-015, SC-016)

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 6.1 | `uv run pytest tests/service/test_adapter_install.py -q` | `81 passed, 1 warning in 15.53s` (10:33:08 to 10:33:26 UTC). Of the 23 codes named in `contracts/adapter-file.md`, six are not in that file: `adapter-library-hash-mismatch`, `adapter-library-no-wheel`, `adapter-load-failed`, `adapter-source-compiled-code`, `adapter-source-invalid`, `adapter-source-local-path`. Each appears in another test module (`tests/product_store/test_adapter_builds.py`, `tests/adapter_files/test_loading.py`, `tests/adapter_files/test_worker_build.py`, `tests/adapter_files/test_source_archive.py`) | passed for that file; the expected "one refusal for each code" is spread over several modules (SC-006) |
| 6.2 | one byte of the stored object of the active version `sample 1.11.0` changed through the S3 API in the `sync-api` container; `plan --config t172-a --version 2` | run `20261201T1032-828287a4` `failed`; `source_read: state=not_started`, `destination_read: state=not_started`; cause "The file of the adapter sample 1.11.0 does not have the size and the SHA-256 that its record states"; the run resource holds `reason: adapter-checksum-mismatch`. The original bytes were written back, and the plan `20261201T1039-89ac7390` printed `adapter: sample 1.11.0` and `planned` | passed (SC-005) |
| 6.3 | `configs register` of a package with `source.adapter: custom_module.Adapter` | `422`, `code: configs-validation`, `finding: code=adapter-override-not-supported severity=error location=/configuration/source/adapter` | passed (US5) |
| 6.4 | substitute: an image `FROM t172-sync:local` that copies `t172extra-1.0.0-py3-any.adapter.zip` into `/opt/infrahub-sync/adapters/`; `sync-bootstrap`, `sync-api` and `sync-worker` recreated on it | bootstrap log: "adapter file of the image skipped: its checksum is not listed file=t172extra-1.0.0-py3-any.adapter.zip", "0 added, 0 made active, 9 present already, 1 not listed"; no row for `t172extra` in `adapter_versions`; `adapters history t172extra` is empty. `adapters list`: `503` (defect above). The three services were then recreated on `t172-sync:local` and the derived image was removed | passed for the start; `adapters list` could not be read (US5) |
| 6.5 | - | - | not run: needs a database of the release before this one (US5) |
| 6.6 | `adapters install --file sample-1.0.0...` (stores 1.0.0 again), `schedules create --name t172-refused --config t172-c --version 1 --cron "* * * * *"`, then `adapters activate sample 1.11.0` | six scheduled runs from 10:34 to 10:38 UTC, each `sync-failed` with `reason: adapter-version-not-validated`. `schedules show`: `state: active`, `consecutive_failures: 0`, `refused_for_adapter: t172-c`, `adapter_refusal_reason: adapter-version-not-validated`, and a warning that these runs do not count as failed runs | passed (SC-014) |
| 6.7 | `t172-sched` stopped by five failed runs (the records file was made unreadable for five minutes, then restored); then `adapters install <scratch>/projects/sample-1.5.0` and `adapters activate sample 1.11.0` | `state: stopped`, `state_reason: repeated-failures` before, after the install and after the activation | passed (FR-041a) |
| 6.8 | - | - | not run: needs the release Compose file (US5) |
| 6.9 | a second override file sets `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR=/tmp/infrahub-sync/unpack-noexec` on `sync-worker`, on a `tmpfs` with `noexec`; `sync-worker` recreated; a plan of `t172-a` (adapter `sample`, platform `any`) and of `t172-ipf` (adapter `ipfabricsync` of the image, platform `linux_aarch64`) | `t172-a`: `planned`; a file with no compiled code is not refused, as `_require_loadable_mount` in `infrahub_sync/adapter_files/loading.py` states. `t172-ipf`: run `20261201T1040-42493b56` `failed` with `adapter-unpack-dir-noexec`, both reads `not_started`, nothing of `ipfabricsync` in the unpack directory; the worker log names `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`. `sync-worker` was then recreated without the second file | passed, with an adapter that holds compiled code (FR-030a) |
| 6.10 | `GET /api/health` without a token | `200`; `"adapters": {"status": "degraded", "versions_that_cannot_run": 0, "newer_maintained_versions": 0, "configurations_not_valid": 1}`; the body holds no adapter name, no version and no cause code | passed (SC-015) |

The configuration `t172-ipf` names a stored credential `ipfabric-token` with a dummy value and the address
`https://ipfabric.invalid`. On the worker without the second override file, its plan
`20261201T1041-bd1259d7` printed `adapter: ipfabricsync 1.0.0.dev0+g21ffea6d` and failed when the adapter
connected to the address, with the failure type `internal_error`.

### Scenario 8: releasing one adapter (SC-009)

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 8.1 | - | - | not run: needs a GitHub run of the release workflows; covered by `tests/test_workflow_contracts.py` (SC-009) |
| 8.2 | `uv run infrahub-sync adapters build adapters/netbox --output <scratch>/files`, then `adapters install --file netbox-1.0.0-py3-any.adapter.zip --reason "quickstart" --yes` | the file was built (`sha256: eea30fc0...7e5014`); the install: `422`, `code: adapter-name-reserved`, `name: netbox`. The stack had outbound network at that time | failed as expected today: the refusal follows FR-020; the conflict with FR-047 is item 1 of the section "Blocked" of `overnight-log.md` (SC-009, FR-047) |
| 8.3 | - | - | not run: needs a GitHub run of the release workflows; covered by `tests/test_workflow_contracts.py` (SC-009) |

### Status of the success criteria named by T172

- SC-001 (a released fix of a maintained adapter reaches every configuration without a Sync release): not
  shown. Scenario 3 ran with the test adapter `sample`. For a maintained adapter, the install of a prebuilt
  file was refused (step 8.2) and the install from an OpsMill release tag did not run (step 4.8).
- SC-010 (install from a source archive with one command, next plan uses it): passed (step 4.1).
- SC-011 (activation with outbound network closed): passed with a substitute (step 3.7).
- SC-012 (no marker file after a build of the marker project): passed (step 4.4).
- SC-013 (no token or password in records and logs): passed for the token of an adapter source only (step
  4.5). No package index with a user name and a password was used, and the bucket was not searched.
- SC-014 (no source read for a configuration version that is not valid): passed (steps 3.6 and 6.6).
- SC-015 (`GET /api/health` shows no adapter name, version or cause code): passed (step 6.10).
- SC-016 (reserved names refused unless from an OpsMill release tag): passed for a directory and for a
  fork at a commit (step 4.8); the OpsMill commit case and the accepted case did not run.

### What remains for T172

- The defect of `adapters list` and `adapters show` on PostgreSQL, then steps 3.4 (`adapters show`) and 6.4
  (`adapters list`) again.
- Steps that need an OpsMill release tag with the layout of `adapters/`: 4.8 (OpsMill at a commit, and the
  accepted case), 4.9, 5.4.
- Step 5.3: the case "the active version is older than the five most recent" needs a way to keep an older
  version active through an install, or a new reading of the step.
- Steps that need another set-up: 6.5 (a database of the earlier release), 6.8 (the release Compose file),
  8.1 and 8.3 (GitHub runs).
- Step 8.2 waits for the decision on item 1 of "Blocked" in `overnight-log.md`.

### State left by the Phase 11 run

- `docker compose -p t172-quickstart ... --profile sync --profile infrahub down`, without `-v`, at 10:43
  UTC: no container and no network of the project are left. The images `t172-sync:local` and
  `t172-sync-derived:local` were removed.
- Volumes left for the product owner to remove: `t172-quickstart_database_data`,
  `t172-quickstart_database_logs`, `t172-quickstart_object-store-data`, `t172-quickstart_postgres-data`,
  `t172-quickstart_storage_data`, `t172-quickstart_workflow_data`, `t172-quickstart_workflow_db`.
- No other Compose project was changed. Nothing was pushed or posted.
- The override files, the helper, the test projects and the saved outputs are in the scratch directory of
  the session, which is not durable.

### Re-run of the steps blocked by the defect, 2026-12-01, on `d9362eedc`

Run from 11:00 to 11:08 UTC. Commit `beeea089d` changes `read_adapter_names` to list the adapter names with
`GROUP BY`; the head was `d9362eedc`, with a clean worktree.

Set-up: `t172-sync:local` rebuilt from `d9362eedc` (ID `sha256:896de530f11b...`), then the same `up -d --no-build
--wait` as above, with the same override file, on the seven volumes that the first teardown kept. The start
found the state of the end of the run: "adapter files of the image: 0 added, 0 made active, 9 present already,
0 not listed".

Limit: step 3.4 ran in the middle of scenario 3. This re-run reads `adapters show` on the state at the end of
the run (after scenarios 4 to 6), not on the state of step 3.4.

| Step | Command (summary) | Observed | Outcome |
| --- | --- | --- | --- |
| 3.4, `adapters show` | `adapters show sample` | `active_version: 1.11.0`, `origin: installed by an administrator archive`, `configurations: 3`; one line for each version: 1.0.0, 1.5.0, 1.9.0, 1.10.0 `kept`, 1.11.0 `kept active`, the other six `removed`; `not_valid: t172-c (20261201T1019-684084a5, version 1)`. `adapters show netbox` prints the version of the image with `origin: from the Sync image`. The log of `sync-api` holds no `ProductStoreProviderError` | passed (FR-022, US1) |
| 6.4, `adapters list` | a derived image rebuilt `FROM` the new `t172-sync:local`, with `t172extra-1.0.0-py3-any.adapter.zip` copied into `/opt/infrahub-sync/adapters/`; `sync-bootstrap`, `sync-api` and `sync-worker` recreated on it; `adapters list`; `adapters show t172extra` | bootstrap log: "adapter file of the image skipped: its checksum is not listed file=t172extra-1.0.0-py3-any.adapter.zip", "0 added, 0 made active, 9 present already, 1 not listed". `adapters list` prints eleven adapters: the nine of the image, `marker` and `sample`; no `t172extra`, and no `slow`, whose only build failed. `adapters show t172extra`: `404`, `adapter-not-found` | passed (US5) |

The kept versions of `sample` agree with FR-058. The installs of 1.0.0 (step 6.6) and 1.5.0 (step 6.7) stored
those versions again, and each install removed the oldest kept version (1.7.0, then 1.8.0). Five versions are
kept, and the active version is among them.

With these two steps, the steps of scenarios 3 to 6 and 8 that failed because of the defect have passed. What
remains for T172 is the list under "What remains for T172" above, without its first item.

State after the re-run: `down` without `-v` at 11:08 UTC; no container or network of `t172-quickstart` is
left; the images `t172-sync:local` and `t172-sync-derived:local` were removed. The same seven volumes are
left for the product owner: `t172-quickstart_database_data`, `t172-quickstart_database_logs`,
`t172-quickstart_object-store-data`, `t172-quickstart_postgres-data`, `t172-quickstart_storage_data`,
`t172-quickstart_workflow_data`, `t172-quickstart_workflow_db`.

## Phase 13 follow-up on 2026-12-02 (T172)

The run started on `83d16e5b7` with three disposable Compose projects.
`t172-dec02` used the development Compose file and its own Infrahub on port 58000.
`t172-dec02-release` used the operator Compose file on port 58002.
`t172-dec02-offline` used that same file with an internal-only Docker network. Its CLI ran
inside the API container. The projects had separate databases, buckets and generated credentials.

### Worker admission and source builds

The first sample archive created job `build-ab2518f89bfe41f5a95514f8c1a100dc`.
The build worker refused its Prefect flow before claiming the job. Prefect expanded the submitted
`build_job_id` into the parameters of the shared flow, including `stage: sync`, null identifiers and
false confirmation flags. The worker expected a dictionary with exactly one key. The sync worker also
treated Prefect's default `build_job_id: null` as a build request. Container health checks had passed.

After correcting admission (commit `b4729d2`) and restarting the two workers, a fresh job
(`build-57e6868b01084bda8c3e0c054637df2b`) went from waiting to building to built. Version 1.1.0
had the same SHA-256 as the host-built sample file. This was a fresh submission, not recovery of the
original job.

| Quickstart steps | Observations |
| --- | --- |
| 3.2–3.6 | Installed sample 1.0.0, registered three configurations, and checked 1.1.0. The check found the retired `encoding` setting in exactly one configuration and left 1.0.0 active. After install, plan `20261202T2155-0f48c82e` produced one operation. The invalid configuration failed in `20261202T2155-f1a6a864`. The earlier run covers the scheduled version. |
| 4.5, 4.6, 4.11 | A TLS Git fixture served the marker project at tag `v1`. Its lock pinned a local wheel served over TLS by an authenticated package index. Both certificates used a test CA, and the worker had a netrc secret. The proxy recorded five Git CONNECT requests and two index CONNECT requests. After adding only the Git host to `NO_PROXY`, the next install added two index CONNECTs and zero Git CONNECTs. Both jobs built the same file (`a85450f5…539d1`). The subsequent source check returned `libraries not checked`, with no file checksum or history ID. |
| SC-013 | Searched the API, sync worker, build worker and Prefect server logs, the PostgreSQL dump and all 16 objects in the development bucket, including archive contents. None contained the fixture Git token, proxy password or index password in plain text or the tested HTTP Basic encoding. |
| 4.7 | Restarted just the API with source builds disabled. Directory install, directory check, source install and source check each returned `adapter-source-builds-disabled`. A prebuilt file checked and installed successfully. Restored source builds afterward. |
| 4.10 | Paused the fixture server, submitted a new job, waited for `building`, and killed only the build worker. After the fixture resumed, job `build-29b0e65fe4d449abbe48abca04d963a6` ended with `adapter-build-worker-lost`. |
| 5.1–5.2 | Removing active sample 1.0.0 returned `adapter-version-active`. Removing inactive 1.1.0 succeeded, and activating it then returned `adapter-version-not-kept`. |
| 5.3–5.4 | Installed an administrator's NetBox file, removed the previous image version and reran bootstrap. The removed image version stayed removed. With 1.0.0 active, six successive bootstraps used image manifests carrying NetBox 1.0.1 through 1.0.6. The final listing showed 1.0.0 active, 1.0.1 removed and 1.0.2 through 1.0.6 kept. |
| 6.5 | Started the published 3.0.0a6 image with the Compose file from its tag. Registered a Prometheus scrape configuration and an annual schedule. Started the current release Compose services and corrected image against those same volumes. The schedule remained readable and the Prometheus history showed `Sync (start)` activating the image version. Plan `20261202T2158-1dde9608` produced one create operation from a local metrics fixture. The seeded configuration was valid. |
| SC-001, local maintained file | Built a local Prometheus 1.0.1, installed it on the upgraded stack with the reserved-name override, and planned the existing configuration again. Run `20261202T2204-d04f11f5` produced one create on the same Sync image. This exercises the local install route. |
| 4.9, image version | With default build-index settings, plan `20261202T2206-19873034` used the image's `ipfabricsync` and produced two creates. A disposable HTTPS fixture served the recorded IP Fabric responses through the vendor client's normal HTTP interface. |
| 6.8 | The release worker had `exec,size=512m` on `/var/lib/infrahub-sync-unpack`. For run `20261202T2158-51ad668d` it logged `adapter loaded for the run` for the 33,235,599-byte msgraphsync file. The plan subsequently failed on its dummy configuration. This checks compiled loading only. |
| 8.2 | Built NetBox 1.0.0 on the host. On the internal-only stack the install was refused without the override, succeeded with it and printed the trust warning. History recorded `file under a reserved name`, and the install event carried `reserved_name_override: true`. Files declaring `infrahub` and `genericrestapi` were refused even with the override. |

### Release-dependent checks still open

GitHub listed no refs under `tags/adapters`. The default branch's workflow list did not include
`trigger-adapter-release.yml`, and the published 3.0.0a6 release had no assets. The workflow in this
checkout publishes to PyPI and creates a GitHub release. No external publication was attempted.
Consequently steps 4.8 and 4.9 still lack a live install from an official adapter release tag,
and steps 8.1 and 8.3 still need the corresponding adapter and Sync releases. T172 remains open.

All three Compose projects were taken down with their volumes. No containers, volumes or networks
with the run prefix remained. The locally built release-test image was removed.

## Phase 14 spike on 2026-12-07: first install of `msgraphsync` through a proxy (T213)

The measurement ran on commit `9f4028fd6` of `feat/git-only-adapter-alpha`, from 16:40 to 16:44 UTC, on an Apple
M5 Pro with OrbStack 7.2.9 (Docker 29.8.2). A throw-away script outside the repository called `prepare_directory`
for `adapters/msgraphsync` with the inputs of `recover_git_directory`. `uv` 0.9.7 reached `https://pypi.org/simple/`
through a local `CONNECT` proxy, the one of `tests/adapter_files/connect_proxy.py`. The work directory and the
`uv` cache were on a Docker named volume. The method and the reading of the numbers are in
[research.md](./research.md), R34.

| Measurement | `linux/arm64`, native | `linux/amd64`, emulated |
| --- | --- | --- |
| First install, empty `uv` cache (3 runs) | 5.65 s, 6.07 s, 6.14 s | 16.88 s, 18.91 s, 14.83 s |
| Second install, `uv` cache kept | 2.51 s | 10.50 s |
| Installed directory | 141.7 MiB, 17,511 files | 140.6 MiB, 17,511 files |
| `directory_digest`, warm page cache (min, median, max of 5) | 0.59 s, 0.60 s, 0.67 s | 1.71 s, 2.70 s, 3.48 s |
| `directory_digest`, page cache cleared (min, median, max of 5) | 0.80 s, 0.96 s, 1.30 s | 2.67 s, 2.95 s, 3.65 s |

- Each install time includes the one digest that `prepare_directory` computes at its end.
- Each first install opened 48 tunnels through the proxy, to `pypi.org:443` and `files.pythonhosted.org:443`. The
  second install opened none: `uv` installed from the kept cache with `--offline`.
- The amd64 times come from emulation on the arm64 host and are not representative. No native amd64 computer was
  available.
- The published 3.0.0a7 image has no `uv` on its path, so the amd64 run mounted the amd64 `uv` 0.9.7 binary of
  `ghcr.io/astral-sh/uv:0.9.7`.
- SC-008 (1 second to load a pre-heated version): the digest of `msgraphsync` alone takes 0.60 s with a warm page
  cache and up to 1.30 s with a cleared one on arm64. The import time is not measured.

The Docker volumes of the run were removed. The images `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a7` (amd64)
and `ghcr.io/astral-sh/uv:0.9.7` (amd64) stay in the local image store.

## Phase 14, chunk 12 on 2026-12-08: the rewritten quickstart was not run (T291)

`quickstart.md` was rewritten for the Git-only model on 2026-12-08. None of its scenarios ran in a development stack:
Docker gave no answer on the computer of the unattended run since chunk 5 (2026-12-07), and the run did not try to
start it. The offline parts that the scenarios name ran in the unit tests of their chunks. The Git server of the
development stack (scenario 9) ran on the computer without a container: `tests/dev_stack/test_git_server.py` writes
the repository from a stand-in checkout, serves it with `development/git_server.py` and fetches a commit at depth one
over HTTPS. A run in a development stack of its own project name is still to do.
