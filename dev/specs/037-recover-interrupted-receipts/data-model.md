# Stored data: receipts

No table, column or index is added or removed. The meaning of two existing parts of
`mutation_receipts` changes. See [research.md](research.md) R2 and R3.

## `mutation_receipts`

| Column | Today | After this change |
| --- | --- | --- |
| `state` | `reserved` → `processing` (claim) → `accepted` (answer stored in a separate transaction). `processing` → `reserved` on a release | Same states. For the requests of the spec, `processing` → `accepted` happens in the transaction of the change. A `processing` receipt older than the reclaim age can be claimed again |
| `updated_at` | Time of the last state change; read by nothing | Also the **claim time**: the value that `claim_mutation` sets and returns. The transaction of the change checks it before it stores the answer |
| `response_status`, `response_body` | Written by `complete_mutation` | Written in the transaction of the change. For a schedule, `response_body` is replaced once after the match with Prefect, while `state` stays `accepted` |

## State transitions

```text
reserved --claim--> processing(claimed at T)
processing(T) --change and answer, one transaction, check T--> accepted
processing(T) --error in a live process, release with T--> reserved
processing(T2) --release with T--> unchanged (the claim belongs to the newer attempt)
processing(T), T older than the reclaim age --claim--> processing(T2)
processing(T2) and a late commit that checks T --> the commit fails, its change is rolled back
```

## `ReceiptAnswer` (in memory, not stored)

What a service passes to a store write so that the write stores the answer in its transaction.

| Field | Meaning |
| --- | --- |
| `receipt_id` | The claimed receipt |
| `claimed_at` | The claim time that `claim_mutation` returned; the check of the fence |
| `status` | The HTTP status of the answer |
| `body_for` | Builds the answer body from the row that the transaction wrote, such as the adapter version or the stored credential |
| `events` | Audit events saved with the answer, such as the accepted configuration or schedule event |

The redacting store wrapper redacts `receipt_id`, the body and the events with the request's
secrets, as `complete_mutation` does today.

## Constant

| Name | Value | Reason |
| --- | --- | --- |
| Reclaim age | 15 minutes, a parameter of the store for tests | Longer than the longest request: an adapter install fetches for up to 600 seconds, then runs its checks |
