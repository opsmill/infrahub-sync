# Evaluation of the `netbox` 0.13.0 and `nautobot` 0.12.0 crates as the read layer of a Rust source reader

Evaluated on 2026-12-12 by a subagent of the session that wrote spec 039, on the product
owner's request. The author of the spec compared the main figures and the behaviour checks of
this report with the files under `results/`; they match.

How each claim was checked: **[R]** run on the evaluation machine, **[S]** read in the crate
source, **[C]** read in the publisher's changelog, compatibility table or crates.io metadata,
**[N]** not verified.

`REG` is the Cargo registry folder, `~/.cargo/registry/src/index.crates.io-*`.

## Verdicts

**NetBox: do not use the library as the read layer. Read with plain `reqwest`.**

- The typed part (`netbox-openapi`, and `client.dcim().devices()`) must not be used for a sync.
  One record that does not match the compiled NetBox 4.7.4 schema fails the whole page [R].
- The generic part (`Client::resource(path)`, which returns `Resource<serde_json::Value>`, with
  `QueryBuilder` and `Paginator`) does what a sync needs and works [R]. It is about 1,000 lines
  over `reqwest`. It cannot be compiled without `netbox-openapi`, and it has the limits listed
  below.

**Nautobot: do not use the library. Read with plain `reqwest`.**

- The same reasons apply, and three more:
  - the typed models keep only `id`, `object_type` and `url` of every related node, also for a
    `depth=1` answer [R];
  - the schema is Nautobot 3.2.8 only [S];
  - `Client::resource` exists only since version 0.12.0 of 2026-12-05 [C].

## Evidence

The two client crates share almost the same code (`client.rs`, `config.rs`, `pagination.rs`,
`query.rs`, `resource.rs`, compared with `diff` [S]). The behaviour checks were run on `netbox`
only.

| Point | `netbox` 0.13.0 | `nautobot` 0.12.0 | Checked |
| --- | --- | --- | --- |
| Endpoint chosen at run time | `client.resource("dcim/devices/")` returns `Resource<serde_json::Value>` (`REG/netbox-0.13.0/src/client.rs` line 117, `src/resource.rs` line 63). Plugin paths work the same way. | Same (`REG/nautobot-0.12.0/src/client.rs` line 135) | R (NetBox), S (Nautobot) |
| Cost of a typed read converted back to a generic record | 5.6 s against 2.7 to 3.0 s for the generic path. Unknown fields are lost. A key whose value is `null` on a field with one `Option` is dropped (`face`). | Nested fields of related nodes are lost (`status.name`, `device_type.model`, tag names) | R |
| Paging | Follows `next`, one page at a time (`Paginator::next_page`), or `collect_all` into one `Vec`. No `Stream`. Page size through `QueryBuilder::limit`. Each page body is read whole, then decoded. The library requests no pages concurrently; `Resource` can be cloned, so the caller can request offsets in parallel. | Same | S, R |
| Filters chosen at run time | `QueryBuilder::filter(key, value)` takes any name; repeated keys are allowed. `last_updated__gte`, `cf_*`, `tag`, `brief` and `exclude` were encoded correctly. The generated functions take only compiled filter fields (370 on `DcimDevicesListParams`). | Same; `depth` is passed with `param("depth", …)` | R |
| Custom fields and tags | Generic path: unchanged JSON. Typed: `custom_fields` is `HashMap<String, Value>`. | Typed tags keep only `id`, `object_type`, `url` | R |
| Authentication | Sends `Authorization: Token <token>`. With `with_http_client(prebuilt)`, no `Authorization` and no `User-Agent` header is sent. A hook (`HttpHooks::on_request`) can replace the header, for example with `Bearer …`. | Same code. No `Accept` header with an API version is sent. | R (NetBox), S |
| TLS, proxy, timeouts | `with_ssl_verification(false)`; custom CA, proxy, connect and read timeouts through `with_http_client_builder`. `HTTP_PROXY` and `NO_PROXY` are honoured. One total timeout for each request, 30 s by default, which includes the body download. | Same code | R (NetBox; the custom CA was added and the client built, no TLS server was used) |
| Retries and HTTP 429 | GET and DELETE are retried on 429, 5xx, a timeout and a connection error: 3 retries by default, 200 ms doubling, limit 30 s. `Retry-After` is ignored: the server sent `Retry-After: 5` and two retries finished in 0.72 s. No rate limit on the client side. | Same code | R |
| Error types | 401, 403, 404: `Error::ApiError { status, message, body }`, `is_auth_error()`, `is_not_found()`, no retry. Timeout: `Error::Http` with `is_timeout()`. Decode failure in `list` and `paginate`: `Error::Http` with `is_decode()`, not `Error::Json`; the record is named only as "line 1 column N". | Same code | R |
| Strict typed decode | Unknown fields are accepted and dropped. The whole page fails on a missing required field (`site`, `device_type`, `role`), `null` in a required field, a `?brief=1` record, an enum value that is not compiled (`face.value`), and text where a number is compiled. | Required: `device_type`, `status`, `role`, `location` | R (NetBox), S (Nautobot) |
| Server version of the schema | 4.7.4 (file headers in `REG/netbox-openapi-0.13.0/src/models/`). The crate README still says 4.5.9. Versions 0.9 to 0.13 follow NetBox 4.7, 0.5 to 0.8 follow 4.6, 0.4 follows 4.5. | 3.2.8. Versions 0.6 to 0.12 follow 3.2, 0.4 to 0.5 follow 3.1, up to 0.3.1 follow 2.4. | S, C |
| Runtime and HTTP stack | tokio (`macros`, `rt-multi-thread`), `reqwest` 0.13 with `json`, `rustls` and `query` only: no HTTP/2, no gzip (no `Accept-Encoding` header was sent), TLS provider aws-lc-rs. No blocking variant. | Same | S, R |
| Dependencies | 146 packages, against 127 for plain `reqwest` with the same features | 170 in `cargo tree`, same as `netbox` | R |
| Minimum Rust version, licence, `unsafe` | 1.91 (`netbox-openapi` declares none; edition 2024). MIT; the package holds no LICENSE file. No `unsafe` in the source. | 1.91, MIT, no `unsafe` | S, C |
| Tests | 78 test functions with `httpmock`; the tests against a live server are `#[ignore]`. The generated crate has none. | 90; the generated crate has none | S, not run |
| Releases in 2026 | 31. The changelog marks breaking changes in 0.6, 0.9, 0.10, 0.11, 0.12.0, 0.12.2 and 0.13.0. | 19. Breaking changes in most minor versions. | C |
| Compile time of the generated crate (4 CPUs) | 408,779 lines. Release 138 s, debug 108 s, `cargo check` 87 s. Library file 282 MB. Clean release build of the test program: 3 min 17 s, against 45 s with plain `reqwest`. | 366,336 lines. Release 124 s. Library file 240 MB. | R |
| Binary size (release, not stripped) | Generic path only: 7.61 MB, against 7.67 MB for plain `reqwest`. With the typed `Device` read: 9.18 MB. | 7.98 MB with the typed read | R |

The publisher's own engine reads nodes through the generic path. `alembic-adapter-netbox`
0.14.0 uses `Resource::<T>::dynamic(...).paginate(None)?.collect_all()` with a page size of
200, sequentially, and `Resource<Value>` for node endpoints
(`REG/alembic-adapter-netbox-0.14.0/src/netbox/client.rs` lines 73 to 85, `src/netbox/ops.rs`).
It uses typed models only for custom fields, tags and object types. It depends on `netbox` 0.12
and `nautobot` 0.11, not the latest versions [S].

## Measurement

Mock server, 100,000 `dcim/devices` records, 100 pages of 1,000, read from 127.0.0.1. A NetBox
page is 3.34 MB. A Nautobot page at `depth=1` is 4.46 MB. Median of 5 runs (Rust) or 3 runs
(Python). CPU time and peak memory are those of the client process.

The mock server answers from memory, so these figures show client cost only. The time a real
NetBox or Nautobot needs to produce a page was not measured. The records were written for the
evaluation to fit the crate's schema; they were not captured from a real server.

| NetBox case | Wall s | CPU s | Peak MB |
| --- | --- | --- | --- |
| `netbox` typed, page by page | 2.3 | 2.3 | 31 |
| `netbox` typed, `collect_all` | 2.2 | 2.2 | 1,100 |
| `netbox` typed, each record converted to `Value`, page by page | 5.6 | 5.4 | 58 |
| `netbox-openapi` function `dcim_devices_list`, page by page | 2.0 | 1.9 | 34 |
| `netbox` generic (`Value`), page by page | 2.7 to 3.0 | 2.6 to 2.8 | 50 |
| `netbox` generic, `collect_all` | 3.8 | 3.7 | 2,739 |
| `netbox` generic, 4 spawned tasks | 3.6 to 3.8 | 6.1 to 6.5 | 230 |
| `reqwest` + `Value`, page by page | 2.5 to 2.9 | 2.4 to 2.7 | 47 |
| `reqwest` + `Value`, all records kept | 3.6 | 3.5 | 2,734 |
| `reqwest` + `Value`, 4 concurrent pages, decode on blocking threads | 1.5 to 1.8 | 3.4 to 4.1 | 150 |
| `reqwest`, 12 named fields kept at decode, all records kept | 2.6 | 2.5 | 1,200 |
| `pynetbox` 7.9.0, `[dict(r) for r in all(limit=1000)]` | 33.4 | 33.0 | 1,261 |
| `pynetbox`, `threading=True` | 32.6 | 32.2 | 1,811 |
| Python `requests` + `json`, all records kept | 3.7 | 3.7 | 1,257 |

| Nautobot case (`depth=1`) | Wall s | CPU s | Peak MB |
| --- | --- | --- | --- |
| `nautobot` typed, page by page (nested fields dropped) | 1.2 | 1.2 | 31 |
| `nautobot` generic, page by page | 3.1 | 3.0 | 52 |
| `nautobot` generic, `collect_all` | 4.7 | 4.5 | 2,514 |
| `reqwest` + `Value`, page by page | 2.8 | 2.7 | 47 |
| `reqwest` + `Value`, 4 concurrent pages, decode on blocking threads | 1.6 | 3.8 | 152 |
| `pynautobot` 3.3.0, `[dict(r) for r in all(limit=1000, depth=1)]` | 47.7 | 47.5 | 3,529 |
| Python `requests` + `json`, all records kept | 3.7 | 3.6 | 1,158 |

The Nautobot generic figures come from `results/nautobot-rust-rerun.json`; the first run
(`results/nautobot-rust.json`) recorded 4.2 s for the page-by-page case.

What the figures show [R]:

- Every Rust path costs 2 to 4 s of CPU for 100,000 devices. `pynetbox` costs 33 s, almost all of
  it in building `Record` objects. Python `requests` with `json` costs 3.7 s. So the client
  library, not the language, causes the cost, and speed does not separate the crate from plain
  `reqwest`.
- 100,000 records kept as `serde_json::Value` need 2.7 GB, about 27 KB for a 3.3 KB record. This
  is more than Python dictionaries (1.3 GB). Keeping only the configured fields at decode needs
  1.2 GB. The library cannot filter at decode.
- The library fetches and decodes in one call. Decoding inside spawned tasks was slower than
  sequential reading, with the library and with plain `reqwest`. Decoding on blocking threads
  was the fastest case, and only plain `reqwest` allows it. The cause of the slow case was not
  investigated.

## Risks and open questions

- **Recent defects in paging [C].** `netbox`: every page after the first failed until 0.7.0
  (2026-08-07); paging behind a TLS proxy failed until 0.12.1 (2026-11-13). `nautobot`: pages
  after the first failed with 404 until 0.10.0 (2026-11-01), and typed reads of nodes with a
  foreign key, for example a device list, failed until the same version.
- **Typed list failures recorded by the publisher [C].** The `netbox` 0.12.0 changelog says one
  row with a custom `FIELD_CHOICES` value or a translated label "failed the whole list call",
  and that listing IP addresses failed.
- **Maintenance [C].** One owner account on crates.io for both crates. `netbox` has 3,834
  downloads in total. Its README says "co-evolved using ai. pre-release".
- **One schema version for each crate version.** NetBox 3.x to 4.6 and Nautobot 1.x to 3.1 are
  outside what each current version is tested against [C]. No real or older server was tested
  in this evaluation [N].
- **NetBox version 2 tokens.** The crate sends only `Token` [R]. Whether NetBox 4.5 and later
  expect `Authorization: Bearer nbt_…` for the newer token format was not checked against a real
  NetBox [N].
- **Cursor paging.** The generated NetBox 4.7 parameters include `start` ("return results with
  pk >= start … mutually exclusive with offset") [S]. Neither paginator uses it. Whether a Rust
  reader should use it for large tables is open.
- **Build requirement.** The `rustls` feature that both crates fix on `reqwest` 0.13 builds
  aws-lc with a C compiler [R]. A plain `reqwest` reader can choose another TLS provider.
- **Not done.** The crates' own tests were not run. docs.rs was not tried. No HTTPS server was
  used for the custom CA check. The `nautobot` behaviour checks rely on the source comparison
  with `netbox`.

## Files

- `mock-server/`: the server that returns paged records from memory.
- `bench-netbox/src/bin/bench.rs`, `bench-reqwest/`, `bench-nautobot/`: the Rust read cases.
- `bench-netbox/src/bin/checks.rs`, `tls_proxy_check.rs`: the behaviour checks, with their
  output in `results/checks-netbox.txt` and `results/tls-proxy-check.txt`.
- `py/bench_py.py`: the `pynetbox`, `pynautobot` and `requests` cases.
- `run_bench.py`: runs each case several times and records time and memory.
- `results/`: the recorded runs.

The Cargo lock files, the build folders and the publisher's changelogs are not committed. The
changelogs and compatibility tables were read from the `main` branch of
<https://github.com/cyberwitchery/netbox.rs> and <https://github.com/cyberwitchery/nautobot.rs>
on 2026-12-12.
