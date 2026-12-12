# Contract: the Rust client for Infrahub (delivery 2)

Crate `infrahub-client`, in `rust/infrahub-client/`. A library with no Python in it and no
dependency on another crate of this repository, so it can move to a repository of its own.

## Scope

In scope: connection settings, one GraphQL request, the paged read of one kind into record
batches, retries, typed errors.

Out of scope: rendering a query, the schema, node objects, writes, branches, login with a
username and password. The caller gives the query text.

## Settings

| Setting | Default | Source in Sync today |
| --- | --- | --- |
| address | required | configuration package |
| API token | required | stored credential |
| branch | `main` | configuration package, or the run's branch |
| request timeout | 60 s | fixed |
| connect timeout | 10 s | SDK default |
| verify the certificate | yes | `verify_ssl` of the package |
| CA file | none | `INFRAHUB_TLS_CA_FILE` |
| proxy | none | `INFRAHUB_PROXY`; `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` are honoured |
| page size | 500 | package, or `INFRAHUB_PAGINATION_SIZE` |
| concurrent requests | 5 | package, or `INFRAHUB_MAX_CONCURRENT_EXECUTION` |
| retry on failure | off | `INFRAHUB_RETRY_ON_FAILURE` and the related variables |
| rate-limit retry | on, 10 retries | `INFRAHUB_RATE_LIMIT_*` |
| extra headers | none | the caller, for example trace headers |

A setting the client does not support is refused by the caller before the run reads anything:
proxy mounts for separate schemes, and a request priority.

## One request

- `POST {address}/graphql/{branch}`.
- Body: `{"query": <text>, "variables": {...}, "operationName": <name or absent>}`.
- Headers: `content-type: application/json`, `X-INFRAHUB-KEY: <token>`,
  `User-Agent: infrahub-client/<version>`, the extra headers.
- Connections are kept open and reused between requests.
- A response with `errors` is an error, also with HTTP 200.

## The paged read of one kind

1. Send the count query. Read `data.<Kind>.count`.
2. Send the page query once for each offset `0, page size, 2 × page size, …` below the count,
   with the variables `offset` and `limit`, at most "concurrent requests" at a time.
3. Decode each page on a worker thread. Return the pages' record batches in offset order.

- A count of 0 sends no page request.
- A page with fewer nodes than expected is accepted: nodes can be deleted during the read.
- A page is decoded from a list of columns, each a path in `data.<Kind>.edges[]` and a type
  (data model, "Infrahub page columns"). A value absent from the answer is null. A value of
  another type than the column's is an error that names the kind, the column and the node id.

## Retries

| Case | Behaviour |
| --- | --- |
| HTTP 429 | Up to 10 retries. Wait the `Retry-After` value, at most 60 s; without it, a delay that starts at 0.5 s and doubles, with jitter. |
| Connection error, timeout, HTTP 500, 502, 503, 504, or a GraphQL error whose every entry carries one of those statuses | Retried only when retry on failure is on: the delay doubles from the configured value up to the configured maximum, with jitter, until the configured duration is spent. |
| HTTP 401, 403, 404 | Never retried. |

## Errors

| Error | When | Carries |
| --- | --- | --- |
| `Unauthorized` | HTTP 401 | status |
| `Forbidden` | HTTP 403, or GraphQL errors that are permission denials | the server's messages |
| `Certificate` | the certificate is refused | the address's host |
| `Timeout` | no answer in time | the timeout that passed |
| `Unreachable` | the connection cannot be opened or is lost | the address's host |
| `RateLimited` | HTTP 429 after the retries | the number of retries |
| `NotFound` | HTTP 404 | the path |
| `Graphql` | any other `errors` entry | the messages, each capped in length |
| `Decode` | an answer that is not JSON, or a value of the wrong type | kind, column, node id |

No error holds the token, a header value or the request body. The crate's `Debug` output of the
settings shows the token as a fixed placeholder.

## Tests the crate carries

Against a test HTTP server in the same process: each setting; the headers; the count and page
requests and their order; a count of 0; a count that is a multiple of the page size; a short
page; the concurrency limit; each row of the retry table; each row of the error table; the
absence of the token from every error text.
