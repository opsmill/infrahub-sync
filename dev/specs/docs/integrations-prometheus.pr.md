# docs: rewrite the Prometheus adapter page

## Why

The Prometheus adapter page described V2: environment variables, `headers` and `params`, and
example configurations in the V2 format, which the 3.0 Sync API refuses. It started with the
vendor's description of Prometheus, and listed no limits. After this change, a reader can see what
the adapter reads in each mode, install it from `opsmill/infrahub-sync-adapters`, create its stored
credential, write a 3.0 source block, map samples to nodes, and recognize the adapter's limits.

Pattern: single page, on the adapter template of the 3.0 documentation plan (what the adapter reads,
direction, requirements, stored credential, example, settings, example mapping, limits,
troubleshooting).

Out of scope (deferred):

- The repository example `examples/prometheus_to_infrahub (node_exporter)/package.yml` still sets
  `url: "http://localhost:9100"` and names no Infrahub credential (lines 7 and 11-14). Examples will
  be redone and renamed later; the page says to change both before registering.
- The example directory still holds a V2 `config.yml` and generated model files.
- The three adapter defects listed under "Limits" go to the backlog for the adapter owner; this pull
  request changes no code.
- `lookup(...)` written directly in a field `mapping` (`adapter.py:510-514`) is not documented,
  pending a decision.

## What changed

**Sidebar placement:** Integrations > Prometheus adapter (unchanged).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/prometheus.mdx` | Reference, with short how-to sections | What the adapter reads in scrape and API mode, its direction, how to install it, its stored credential, settings, mapping and `lookup()`, limits and troubleshooting |

- **Opening:** what the adapter reads, and one situation (a host inventory from `node_exporter`
  labels), marked with a TODO for the product owner.
- **Direction:** the source role, from the declaration of version 1.0.1
  (`infrahub-sync-adapter.json:4-8` in `opsmill/infrahub-sync-adapters` at `ed49176`).
- **Requirements:** installing the adapter from `opsmill/infrahub-sync-adapters` with
  `adapters sources create` and `adapters install` (`managing-adapters.mdx:152-160`, `302-311`);
  `prometheus-client` provided by Sync (`pyproject.toml:6-14`); an address the worker reaches
  (`write-a-configuration.mdx:70-79`); a private certificate authority (`private-ca.mdx:30-42`).
- **Settings:** only the settings that the declaration allows (`infrahub-sync-adapter.json:9-20`);
  the `undeclared-setting` and `inline-credential-value` findings (`validation.py:255-303`).
- **Mapping and `lookup()`:** the record paths (`adapter.py:204-238`, `107-201`), the record
  identifier (`adapter.py:38-43`, `488-490`), and `lookup()` (`adapter.py:252-346`), shown once
  instead of twice.
- **Limits:** new, each from the code; three were confirmed by running the adapter's functions.
- **Troubleshooting:** the findings at registration and the messages a run fails with
  (`adapter.py:387-425`, `440-447`).
- Removed: environment variables, `headers`, `params`, "Generating the models" (V2 only), the link
  to a branch of the adapter repository.

No URL or anchor that another page links to changed.

## How to review

### What needs reviewer attention

- **`prometheus.mdx:5-10`: the opening.** The host-inventory situation is a recommendation from
  the repository example; no source states why teams sync Prometheus data into Infrahub.
- **`prometheus.mdx:32-60`: requirements and the install command.** The tag `v1.0.1` follows the
  form in `managing-adapters.mdx:158`; the published tag name is not known yet.
- **`prometheus.mdx:213-232`: limits.** Three are defects in `adapter.py`, unchanged on `main` of
  `opsmill/infrahub-sync-adapters` (`ed49176`):
    - `lookup()` with a dotted `match_path` and no default returns the text `None` (`adapter.py:328`);
    - a `match_path` with no dot matches the label `dialer_name` (`adapter.py:330-346`);
    - `help` and `type` are empty for counter `_total` samples and histogram `_bucket`, `_sum` and
  `_count` samples (`adapter.py:213-236`).

### Open questions for the reviewer or SME

- [ ] **Why teams sync Prometheus data into Infrahub.** Telegraf and Grafana document what their
  Prometheus integration reads, but the reason for this one is a product question. Please confirm or
  replace the opening (TODO at `prometheus.mdx:10`).
- [ ] **Tag of version 1.0.1** in `opsmill/infrahub-sync-adapters` (TODO above the install command).
- [ ] **Floating-point values.** `value` is always a float (`adapter.py:232`). Does an Infrahub
  Number attribute accept `1500.0`, and does a plan show a change on every sync? (TODO in "Limits".)
- [ ] **Destination role.** The page states the source role of version 1.0.1 only.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files in "build"`), with
  `onBrokenLinks: 'throw'`; no broken links or anchors reported.
- Lint: `uv run rumdl check docs/docs/integrations/prometheus.mdx`, no issues; Vale 0 errors,
  0 warnings, 0 suggestions; manual word check (`simple`, `simply`, `easy`, `easily`, `just` and the
  house words) found nothing.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections
  ledger, overview page content, thin input.
- Subject walk: 72 entries listed, 18 rewritten. Verb walk: 23 entries listed, 3 replaced. Both in
  `dev/specs/docs/integrations-prometheus.checks.md`.
- Rules read: `gate-discipline.md`, `step-0-triage.md`, `step-0.5-detect-repo.md`,
  `step-1-preflight.md`, `step-2-audit.md`, `step-2.5-spec-review.md`, `step-2.7-content-audit.md`,
  `domain-lifecycles.md`, `no-customer-pii.md`, `corrections-ledger.md`, `step-3-outline.md`,
  `docs-navigation-map.md`, `product-terminology.md`, `decision-rules.md`,
  `overview-page-content.md`, `single-page-merge.md`, `step-4-create-files.md`, `voice-and-tone.md`,
  `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`,
  `failure-modes.md`, `checking-prose.md`, `step-6-build-verify.md`, `step-8-cross-reference.md`,
  `audit-rigor.md`, `spec-drift.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`,
  `step-11-lint-commit-push.md`. Not read: `step-5-sidebar.md` and `step-7-redirects.md` (no sidebar
  or URL change), `tutorial-shape-test.md` (no tutorial).

## Impact & rollout

- **Backward compatibility:** no URLs changed. Step 7 skipped: this repository has no redirects
  mechanism, and the URL does not change.

## Checklist

- [ ] Changelog fragment: not needed, documentation-only change.
- [ ] I have reviewed AI generated content.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
