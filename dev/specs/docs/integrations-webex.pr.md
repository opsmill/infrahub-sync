Title: docs: rewrite the Webex adapter page

# Why

The Webex adapter page did not say what the adapter reads before it described its packaging. It
kept a section on running the adapter outside the Sync service, which 3.0 does not support, and it had
no section on limits. After this change, the page follows the order of the other adapter pages:

- what the adapter reads, and when to choose it;
- direction;
- requirements;
- the stored credential;
- an example sync configuration;
- settings;
- an example mapping;
- limits;
- troubleshooting.

It also states what the code does when the Webex token expires: the adapter never renews it, and a
401 stops the sync.

Pattern: single page, `docs/docs/integrations/webex.mdx`, unchanged path.

Out of scope (deferred):

- The Integrations overview (`docs/docs/integrations/overview.mdx` lines 15-25) does not list Webex.
  It is a separate page.
- The credential table of "Store source credentials" (`docs/docs/integrations/credentials.mdx` lines
  90-95) does not list `webex`. It is a separate page.
- "Shared REST code" in `docs/docs/integrations/git-runtime.md` lines 118-126 says an install refuses
  a lock that takes a library from a sibling directory. Version 1.1.0 of the Webex adapter takes
  `genericrestapi` from `../genericrestapi` (`adapters/webex/pyproject.toml` in
  `opsmill/infrahub-sync-adapters` at `ed49176`). Its changelog says that installing it needs a Sync
  version that accepts this dependency. This branch's lock check still lists `directory` among the
  refused sources (`infrahub_sync/adapter_files/lock.py:69-70`). The page leaves a TODO, and
  `git-runtime.md` needs updating when that Sync version exists.
- The example `examples/webex_to_infrahub/` has no `package.yml`. Examples will be redone later.

## What changed

Sidebar placement: Integrations > Webex adapter (unchanged).

| Section | Before | After |
| --- | --- | --- |
| Opening | "Use this adapter": the adapter project, shared REST code, install | What the adapter reads and when to choose it (`infrahub_sync_webex/adapter.py:28-29`, `110-113`) |
| Direction | Table | Table plus the declaration's `roles` for version 1.1.0 (`infrahub-sync-adapter.json` lines 6-8) |
| Requirements | Spread over the opening | Installed version, token scopes, Infrahub kinds; install command with `--ref v1.1.0` |
| Stored credential | "Credentials" and three refusal messages | Field `token` only, never renewed, a 401 stops the sync (`client.py:92-128`, `168-169`, `397-398`) |
| Direct adapter use | Environment variables and `service_app` | Removed (3.0 does not support it) |
| Example | Block with every setting, four steps | The example's source block and four steps |
| Settings | Included `auth_method` and four `*_env` settings | Only the declaration's `allowed_settings` (`infrahub-sync-adapter.json` lines 9-19) |
| Example mapping | Table | Table with the Webex field names; `parent` and `details` example |
| Limits | None | Full read, no renewal, request count, records without an ID, deletes not applied, no `skip_unresolved_references` |
| Troubleshooting | Eight rows | Eleven rows with the literal message, cause and action |

Adapter code is cited from `opsmill/infrahub-sync-adapters` `main` at `ed49176`. Paths are relative
to `adapters/webex/`.

## How to review

### What needs reviewer attention

- **`webex.mdx:5-7`: when to choose the adapter.** The situation is reasoned from the version 2
  page (line 5) and from a request to combine several Webex calls into one node. Please confirm it.
- **`webex.mdx:22-36`: install command and dependency.** The tag `v1.1.0` is not published yet. Two
  TODO comments mark the tag and the Sync version that accepts the `genericrestapi` dependency.
- **`webex.mdx:42-60`: token behavior.** It states only what the code does. A TODO comment marks the
  missing guidance on token kind, lifetime and scheduled syncs.
- **`webex.mdx` "Limits": the request-count line.** "For a large inventory, `parent` and `details`
  add the most requests" is reasoned from `adapter.py:117-161`.

### Open questions for the reviewer or SME

- [ ] **Token guidance:** which kind of Webex access token to store, how long it lasts, and how a
  scheduled sync keeps running. The adapter README calls the missing service app an open decision.
  Airbyte's Okta source page states token expiry in its prerequisites. Please supply this, or confirm
  that it is out of scope.
- [ ] **Release tag:** the tag name of version 1.1.0 of the Webex adapter in
  `opsmill/infrahub-sync-adapters`.
- [ ] **Sync version for the dependency:** the first Infrahub Sync release that installs an adapter
  whose lock takes `genericrestapi` from `../genericrestapi`.
- [ ] **Unresolved text references:** what a sync does with a record whose `locationId` names a
  location that was not read, for example because a filter removed it. The version 2 option
  `skip_unresolved_references` handled this, and version 1.1.0 refuses it.
- [ ] **Example package:** the example needs a 3.0 `package.yml` when the examples are redone.
- [ ] **Example links** point to `feature/v3-develop`, because the example is not on `main`. Please
  confirm which branch the 3.0 pages link to.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed with `[SUCCESS] Generated static files in "build"`, with no broken
  links and no broken anchors.
- Lint: `uv run rumdl check docs/docs/integrations/webex.mdx` found no issues. Vale
  (`vale docs/docs/integrations/webex.mdx`, the repository's `.vale.ini`) gave 0 errors, 0 warnings
  and 0 suggestions after three spelling fixes. The manual word check for simple, simply, easy,
  easily and just found no match. `uv run invoke docs.lint` runs rumdl only in this repository.
- Step 9 audit, each pass by name: factual, placement, customer data, voice failure modes,
  terminology, corrections ledger, overview page content, thin input. The thin-input pass found that
  the why-layer and the token guidance have no source; they are listed as open questions.
- Subject walk: 137 sentences listed and 10 rewritten; 4 more were kept and flagged for review. Verb
  walk: 47 verbs listed and 4 replaced. Both are in `dev/specs/docs/integrations-webex.checks.md`.
- Rules read:
  - `01-principles/gate-discipline.md`
  - `02-workflow/step-0-triage.md`
  - `02-workflow/step-0.5-detect-repo.md`
  - `02-workflow/step-1-preflight.md`
  - `02-workflow/step-2-audit.md`
  - `02-workflow/step-2.5-spec-review.md`
  - `02-workflow/step-2.7-content-audit.md`
  - `04-infrahub/domain-lifecycles.md`
  - `01-principles/no-customer-pii.md`
  - `01-principles/corrections-ledger.md`
  - `02-workflow/step-3-outline.md`
  - `04-infrahub/docs-navigation-map.md`
  - `01-principles/product-terminology.md`
  - `03-patterns/decision-rules.md`
  - `03-patterns/overview-page-content.md`
  - `03-patterns/single-page-merge.md`
  - `02-workflow/step-4-create-files.md`
  - `01-principles/voice-and-tone.md`
  - `01-principles/actors-and-causality.md`
  - `01-principles/right-altitude.md`
  - `01-principles/explain-and-describe.md`
  - `01-principles/steps-vs-sections.md`
  - `01-principles/failure-modes.md`
  - `01-principles/checking-prose.md`
  - `02-workflow/step-5-sidebar.md`
  - `02-workflow/step-6-build-verify.md`
  - `02-workflow/step-7-redirects.md`
  - `02-workflow/step-8-cross-reference.md`
  - `01-principles/audit-rigor.md`
  - `01-principles/spec-drift.md`
  - `02-workflow/step-9-pre-pr-audit.md`
  - `02-workflow/step-10-pr-description.md`
  - `02-workflow/step-11-lint-commit-push.md`

## Impact & rollout

- **Backward compatibility:** no URLs changed. No other page links to an anchor of this page.

## Checklist

- [ ] Changelog: not needed, because this is a documentation-only change.
- [ ] I have reviewed AI generated content

🤖 Generated with [Claude Code](https://claude.com/claude-code)
