# Outline: Sync configuration reference

- Path: `docs/docs/reference/config.mdx`. Page type: reference. Work type: rewrite. Plan entry: plan.txt lines 3748 to 3799. Target 120 to 180 lines; before: 170 lines; after: about 130.
- Gate summaries (no user available): the work is a rewrite of one reference page. Audit: the old page mixed a field table with a 50-line explanation of write order, a note on the removed `store`, the Prefect remote run, and mapping tables that duplicate the Schema mapping reference. Scope: the plan entry. Left out: the mapping tables (moved to `reference/schema-mapping.mdx`), the Prefect remote run text (removed with that page).
- Sections: one-sentence definition with links; complete example; summary table of every field; top-level keys; `configuration` fields; adapter block (with where settings come from at run time); `order`, `schema_mapping`, `diffsync_flags`, `incremental`; Automatic write order (kept short, anchor kept because `mapping/write-a-configuration.mdx` links to it); removed `store`.
- Sources: `infrahub_sync/configuration/models.py` lines 463 to 663 (fields, defaults, the two extra top-level keys, `adapter` on the source); `infrahub_sync/__init__.py` lines 168 to 194 and 258 to 300 (flags); `docs/docs/reference/validation-messages.mdx` (finding codes); `docs/docs/reference/incremental-extraction.mdx` lines 16 to 26 (`incremental` not used); previous version of this page (write order, run-time settings).
- Not moved: the tier and plan-ordering internals of the old "Automatic write order" section are dropped from the customer page (`dev/knowledge/plan-artifact.md` already covers the plan order). The plan puts the write order explanation in "How Infrahub Sync works"; that page is another agent's page, so a short, kept section stays here.
- Open: `configuration_metadata`, `omissions`, the other DiffSync flags (TODO in the page; in the questions file).

## Revision round (full pass against the code)

Gate summaries (no user available). Triage: smaller update to a reference page, kept as a rewrite scope. Placement: unchanged, Reference section. Pattern: one page. Rules read: all files of the Start, Research, Draft, Build and Ship rows of the skill table; Plan row `step-3-outline.md`, `docs-navigation-map.md`, `product-terminology.md`. Not read, with reason: `overview-page-content.md`, `comparison-page.md` (the page is neither an overview nor a comparison), `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change), `section-wide-migration.md` (one page), `step-2.5-spec-review.md` (the plan entry was treated as the agreed structure and checked in step 3).

Findings from the audit, each now fixed in the page:
- The destination `name` row said `infrahub` only: Peering Manager declares `destination` (adapters repo `adapters/peeringmanager/infrahub-sync-adapter.json`; `infrahub_sync/adapter_files/declaration.py` lines 1 to 12).
- "Every kind in `order` needs an entry": no check exists. `load()` reads only `top_level` kinds (`infrahub_sync/__init__.py` 546-554; `potenda/__init__.py` 624-625). Page now says registration does not check, and a TODO keeps the unknown failure.
- Four top-level keys (`models.py` 652-663): `configuration_metadata` and `omissions` are now documented from code; `omissions` only produces findings (`configuration/warnings.py`).
- `diffsync_flags`: six accepted names (`DiffSyncFlags.__members__`); only `SKIP_UNMATCHED_*` change the plan (`potenda/__init__.py` 635, 1033; the library syncer is not called).
- Settings with a named credential: refused names are `api_key`, `auth`, `password`, `token`, `username` (`models.py` 49, 251-270).
- Destination `adapter` key is refused at parse (`models.py` 282-289); `adapters_path` too (280-281).
- `destination.settings.branch` and `destination-branch-unsupported` (`configuration/runtime.py` 21-33; `validation.py` 574-592).
- Without `identifiers`, every reference is optional for ordering (`dependency_graph.py` 90-99).
- "Pre-rendered adapter classes" removed (no code generated). The "after an upgrade" sentence replaced by the fingerprint rule (`runtime_schema/projection.py` 136-144, `service/flow.py` 508-527).
- Run-time settings bullets re-verified against `configuration/credentials.py`, `adapters/infrahub.py` 94-135 and the adapters repo (aci, ipfabricsync, msgraphsync, webex).
