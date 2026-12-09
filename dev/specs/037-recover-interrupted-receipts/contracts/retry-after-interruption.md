# Contract: a retry with the same key after an interrupted request

This contract describes what a client of the Sync API receives. No route, field, status code or
error code is added or removed. Only the answer to one situation changes: a retry with the same
`Idempotency-Key`, from the same account and with the same request content, after the first
attempt was interrupted between its change and its stored answer.

## Requests covered

Every request that takes an `Idempotency-Key` and changes stored state:

- `DELETE` of an adapter version (`adapters remove`).
- Adapter install (`adapters install`, with or without `--check`).
- Adapter source create, token change and delete (`adapters sources`).
- Stored credential create, change, describe and delete (`credentials`).
- Schedule create, change, pause, resume, delete and take over (`schedules`).
- Configuration registration and new configuration version (`configs`).
- Run start (`plan`, `sync`), `verify`, `apply`, `runs resume` and `runs cancel`.

## Answers

| Situation when the retry arrives | Answer today | Answer after this change |
| --- | --- | --- |
| First attempt finished and stored its answer | The stored answer | Unchanged: the stored answer |
| First attempt running for less than 15 minutes | `409 idempotency-in-progress` | Unchanged: `409 idempotency-in-progress` |
| First attempt running for 15 minutes or more | `409 idempotency-in-progress` | The retry runs. The first attempt then answers `409 idempotency-in-progress` and saves nothing |
| First attempt saved its change, then the process stopped | `409 idempotency-in-progress`, on every retry | The answer of the saved change, the same status and body as an uninterrupted request |
| First attempt stopped before its change was saved, less than 15 minutes ago | `409 idempotency-in-progress` | Unchanged: `409 idempotency-in-progress` |
| First attempt stopped before its change was saved, 15 minutes or more ago | `409 idempotency-in-progress`, on every retry, for most requests | The request runs as a first attempt |
| First attempt failed with an error in a live process | Depends on the request; a configuration `503` left `409` on every retry | The request runs as a first attempt, at once |
| Same key, different content | `409 idempotency-conflict` | Unchanged |

## Guarantees

- One request makes its change once, whatever the number of retries.
- One request has one audit event of acceptance.
- A stored answer holds no secret value; it is redacted as stored answers are today.
- The `mutation_id` in an answer is the receipt of the first attempt.
