# Why

A reader with a whole situation, such as keeping Infrahub current from a system another team runs, found one example for each topic and no complete walkthrough. After this change, the Guides section has an overview that names each guide, and three guides: keep Infrahub current from a system another team owns, build inventory from IP Fabric or Slurp'it, and best practices for production syncs.

Pattern: section overview plus single-page guides. Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), lines 2243-2700.

Out of scope (deferred):

- The sidebar, redirects and removal of old pages are done once at merge, because other groups work in parallel.
- Links from the overview to guides that another group writes (map NetBox and Nautobot data, feature equivalents, REST API without an adapter) and to "Run your first sync": these pages do not exist on this branch, so the overview names them as text with a TODO.
- Best-practices rules that no source supplies (practices 1, 3, 4, 6 and 7 hold only what the product does).

## What changed

| File | Type | Covers | Sidebar entry | Old pages it replaces |
| --- | --- | --- | --- | --- |
| `docs/docs/guides/overview.mdx` | Section overview | One line for each guide, in three groups | Guides, first item | None |
| `docs/docs/guides/keep-in-sync.mdx` | How-to guide | Ownership, filters, a schedule that writes to a review branch, cadence, checking the schedule | Guides > Other source systems, after the NetBox and Nautobot guides | None |
| `docs/docs/guides/inventory-from-discovery.mdx` | How-to guide | Install the adapter, store the credential, map, first plan, schedule; one tab for each tool | Guides > Other source systems | None |
| `docs/docs/guides/best-practices.mdx` | Explanation | Seven production choices, each with a rule, a reason and a link | Guides > Production, last item | None |

No existing page was changed, moved or deleted. The overview uses the plan's titles for the two NetBox and Nautobot guides; the pages still carry their current titles until the guides group rewrites them.

## How to review

### What needs reviewer attention

- **`inventory-from-discovery.mdx`:** the plan said the reader builds a worker image. The adapter pages for 3.0 say an Adapter Manager installs the adapter (`integrations/ipfabric.mdx`:19-20) and that no custom image is built (`integrations/slurpit.mdx`:46), so the guide installs the adapter. The tag form `<adapter>/v<version>` is marked with `TODO(release)`.
- **`keep-in-sync.mdx`:** adds the `owner-not-found` stop and the plan-only schedule, which the plan did not name (`automated-syncs/orchestration.mdx`:227-253).
- **`inventory-from-discovery.mdx`, first paragraph, and `best-practices.mdx`, first paragraph:** the situation is reasoned from the plan and labeled in a comment.

### Open questions for the reviewer or SME

Each question is a TODO comment in the page and is listed on the Notion page of questions.

- [ ] How teams split ownership of data between the source system and Infrahub (`keep-in-sync.mdx`).
- [ ] Whether a sync changes attributes that its mapping does not name (`keep-in-sync.mdx`, `best-practices.mdx`).
- [ ] Which fields the sync owns when a discovery tool and a person edit the same node (`inventory-from-discovery.mdx`).
- [ ] Whether the IP Fabric and Slurp'it adapters trust a private certificate authority, and which API permissions the IP Fabric token needs (`inventory-from-discovery.mdx`).
- [ ] Recommendations for practices 1, 3, 4, 6 and 7, including the limit for a large sync (`best-practices.mdx`).
- [ ] The tag names of the adapter versions (`inventory-from-discovery.mdx`).

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed, no broken links (one run for the group).
- Lint: `rumdl check` found no issues in the four pages. Vale 0 errors, 1 warning on the overview heading "NetBox and Nautobot" (product names, kept). The manual word check found no match.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content and thin input.
- Subject walk: 125 sentences listed, 7 rewritten. Verb walk: 38 verbs listed, 3 replaced. Both in `dev/specs/docs/guides-<page>.checks.md`.
- Rules read: the Start, Research, Plan, Draft, Build and Ship rule files listed in each outline file.

## Impact & rollout

- **Backward compatibility:** no URL changed.

TODO comments in the pages: overview 5, keep-in-sync 3, inventory-from-discovery 5, best-practices 7 (20 lines in total; two are `TODO(release)` tag confirmations).
