# Isolation requirements checklist

- [x] Identify the code that may execute and the authority allowed on each side.
- [x] Cover import, normal work, failure, cancellation, retry and concurrent use.
- [x] Specify legitimate credential release alongside the refusal cases.
- [x] Preserve existing adapter behavior and detached destination stages.
Deployment qualification of an isolated runner was deferred when the operator retained the current
topology. The [scope decision](../spec.md) records the accepted credential checks and the four
strict expected failures that cover the remaining limit.
