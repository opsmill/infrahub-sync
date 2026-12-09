---
title: "Guidelines"
---

## Guidelines

Rules for writing and testing Infrahub Sync code, including adapter rules, repository-wide
testing, and secret redaction. The documentation vocabulary gives the terms that the
documentation uses. For how the system works, see
[Knowledge](../knowledge/index.md); for step-by-step procedures, see [Developer guides](../guides/index.md).

### Adapters

- [Writing an adapter](writing-an-adapter.md) — structure, typing, error handling, logging,
  optional dependencies, and secret handling for a connector.
- [Testing adapters](testing-adapters.md) — the test coverage every adapter must ship and
  the conventions those tests follow.

### Repository-wide

- [Testing](testing.md) — what makes a test worth having: breaking the code under test must
  break the test (killing the mutation), an import-absence claim (such as "this optional
  dependency was never imported") must be asserted in a fresh process rather than checked
  against the current one's `sys.modules`, and a security- or boundary-relevant fix needs its
  own review pass over its diff, not just a green suite.
- [Testing tiers](testing-tiers.md) — which command runs which tier, what each one needs
  before it proves anything, what it writes, and why a skipped check is not a pass.
- [Secret redaction](secret-redaction.md) — rules for any failure path that crosses a
  process boundary: where to sanitize, what to collect, and how over-collection fails.
- [Accounts in records and answers](accounts.md) — record the account identifier, return it
  only in a field that `AccountNameMiddleware` presents, write an account action and its audit
  event in one transaction, and refuse a change to the `admin` account.
- [Changelog and releases](changelog.md) — news fragments, release-intent labels, how a release
  and the container image are published.
- [CI workflows](ci-workflows.md) — shell strictness, secret and input handling, pinning,
  concurrency, and how workflow behaviour is tested.
- [Invoke task names](invoke-tasks.md) — one name per task, the two top-level tasks, how to
  rename or remove a task and its callers, and where development tasks read their settings.

### Documentation

- [Documentation vocabulary](documentation-vocabulary.md) — the terms that the documentation
  uses for each part of Infrahub Sync and each action, what each term means, and the names that
  the web interface, the CLI and the API show where they use a different word.

### Related

- [Knowledge](../knowledge/index.md) — the architecture these rules apply to.
- [Repository tour](../knowledge/repository-tour.md) — where to find the code for each part of the system.
- [Adding an adapter](../guides/adding-an-adapter.md) — the procedure for implementing and testing a new adapter.
- [Decision records](../adr/README.md) — the decisions behind these rules.
- [Constitution](../constitution.md) — the principles these rules serve.
