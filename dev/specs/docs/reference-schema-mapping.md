# Outline: Schema mapping reference

- Path: `docs/docs/reference/schema-mapping.mdx`. Page type: reference, syntax only. Work type: reference rewrite (second round). Plan entry: plan.txt lines 3801 to 3850. Target 200 to 270 lines; before 233; after about 270.
- Model page: Infrahub `docs/docs/reference/schema/attribute.mdx` (summary table with a mandatory column, then one section per option). Read in full for its shape.

## Gate 0, triage (no user available)

- Kind of work: reference rewrite of a page that an earlier round already rewrote. The first round trusted the old text. This round checks every statement against the code at `fa4d86ae5` and the adapters repository at `origin/main`.
- Missing: nothing about product behavior. Not known: what INFP-654 adds to transforms (open question 10, kept as a TODO); whether the adapters that drop `static` values keep doing so in 3.0 (kept as a TODO).
- Route: Step 1, Step 2, Step 3 (the structure and anchors are fixed by the plan entry and by inbound links). One page, one local branch, no push.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

## Gate 2, audit of the existing page (233 lines)

Errors found against the code:

1. `identifiers` is marked Required. It is optional: without it the unique attributes of the Infrahub kind that `fields` maps identify the node (`infrahub_sync/generator/__init__.py` 58-76).
2. `operation` of a filter is marked not required. The model requires it (`infrahub_sync/__init__.py` 141-144; a filter without `operation` fails validation). `value` is typed `any`, not `string` (same lines).
3. The static-values paragraph lists the custom-adapter example among the adapters that drop `false`, `0`, `""` and `[]`. The example keeps them (`examples/custom_adapter/custom_adapter_src/custom_adapter.py` 158). Adapters repository `origin/main`: NetBox, Nautobot, Prometheus, Microsoft Graph and Webex test `is not None` and keep them; ACI, Generic REST API, IP Fabric and Slurp'it test truthiness and drop them; Peering Manager inherits the Generic REST API code and drops them (`adapters/peeringmanager/.../adapter.py` 32, 50). The paragraph also calls the drop "a known defect"; no source says so.
4. The page says "When you register a version with a branch". `configs register` has no branch option; `configs validate --branch <name>` (or `--destination`) reads the destination schema.
5. The transform table says `field` is "the name of the target field". It is the key of the source record that the expression sets; a field mapping then reads it (`infrahub_sync/__init__.py` 1139-1153; `examples/netbox_to_infrahub/sync-configuration.yml` 651-653).
6. The sandbox paragraph says an expression that tries something forbidden "fails the transform with an error that names the field". The record is left out and the plan lists a `transform_failed` problem (`infrahub_sync/__init__.py` 859-869; `plan/problems.py` 93-96).
7. The `reference` paragraph says the value of `mapping` resolves "to the node of that kind with the same identifier". The NetBox, Nautobot, Generic REST API and ACI adapters match the source ID of the nested record; IP Fabric and Slurp'it match identifiers; Prometheus keeps the mapped value unchanged (adapter sources in the adapters repository).
8. The identifiers section says NetBox "does not require them to be unique inside one" VRF. No source gives this. The source for the VRF recipe is the guide "Map NetBox and Nautobot data" and the comments in `examples/netbox_to_infrahub/sync-configuration.yml` 526-529, 642-650.
9. The `mapping` row says Required for every adapter. A source entry without `mapping` is skipped (`infrahub_sync/__init__.py` 620-622) and the Infrahub adapter does not read `mapping` at all.
10. The `not contains`, `contains`, `regex`, `is_empty` and numeric rows hide behavior (`infrahub_sync/__init__.py` 313-329).

Gaps in what the page states: the order in which filters, transforms and field mappings run; that a destination does not use `mapping`, `filters`, `transforms` or `static`; that one kind can have several entries; that a changed identifier value gives a new node and a listed deletion; the validation finding that reports an unusable destination key; the plan problem for a failed transform; that a transform result keeps its Python type.

Checked and unchanged: the three limits of references to a generic kind (`plan/derive.py` 168-191, 316-361; `plan/reference_candidates.py`; `plan/destination_only_peer.py` 122-178); the destination key rule (`plan/keying.py` 200-249; `runtime_schema/worker.py` 447-465); the 14 filter operations; the sandbox classes (`infrahub_sync/__init__.py` 38-60); registration checks only the syntax of an expression (`configuration/models.py` 418-431); `Email`, `URL` and `Color` map to strings (`runtime_schema/models.py` 39-41); NetBox endpoint names are plural.

No claim that two same-name NetBox VRFs fail the read is on this page. The guide "Map NetBox and Nautobot data" (line 186-188) still says so; see "Changes needed elsewhere" in the report.

Neighbouring pages read: `mapping/map-data.mdx`, `integrations/infrahub.mdx`, `integrations/netbox.mdx`, `reference/config.mdx`, `reference/validation-messages.mdx`, `guides/map-netbox-nautobot-data.mdx`.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Gate 2.7, comparable docs and gaps

- Benchmark: Infrahub `reference/schema/attribute.mdx` (named in the plan entry). It has a summary table with a mandatory column and one section per option. Other external references were not read: no web access in this session; the plan entry names the model page and that is the one the reviewer will compare against.
- Domain operations (domain-lifecycles has no row for sync mappings; the row is built from the code): write a mapping, register, validate, plan (read, filter, transform, map, key, match), apply (creates and updates only), change an identifier value later. The page now covers what each does to a mapping option: validation findings, the plan problems a mapping produces, and the new node plus deletion that a changed identifier gives.
- Sourceable proposals adopted: the order of filters, transforms and field mappings; one entry serves source and destination; several entries for one kind; the plain precedence of `static`; the unusable-key finding; the transform failure problem.
- Questions only the owner can answer: what INFP-654 adds to transforms (TODO kept); whether the adapters that drop falsy `static` values change before 3.0 (TODO added).
- Rules read since the last gate: none beyond the Gate 2 line.

## Gate 3, outline

- Placement: Reference > Sync configuration (sidebar entry exists, `reference/schema-mapping`). Quadrant: reference. Pattern: single page. No new files, no sidebar change.
- Scope options: (a) fix the errors only, about 20 changed lines; (b) fix them and add the missing syntax facts above, about 40 added lines. Recommendation: (b), because the page is the only place that lists these options and every gap is a fact a reader checks while writing an entry. Left out on purpose: the validation procedure (`mapping/register-and-validate.mdx`), NetBox and Nautobot patterns (`guides/map-netbox-nautobot-data.mdx`), how to choose identifiers (`mapping/map-data.mdx`).
- Sections, anchors kept: opening; entry options (`#name-and-mapping`); field mappings (`#direct-and-nested-mappings`, `#static-values`, `#references-to-other-kinds`, `#limits-of-references-to-generic-kinds`); `#identifiers` (`#destination-key-for-infrahub-writes`); `#filters` (`#filter-operations`); `#transforms-and-custom-jinja-filters`; related pages. New: `### Several entries for one kind` under the entry options.
- Why-layer: reference page; the reader opens it to check the syntax of one option. Situation reasoned from the plan entry (CLAUDE RECOMMENDED there). No opening claim that is not on the page.
- Pull request scope: one local branch; the coordinator merges.
- Sources: plan entry (plan.txt 3801-3850); code at `fa4d86ae5` as cited above; adapters repository `origin/main` (`adapters/*/adapter.py`); `examples/`.
- Open: INFP-654 (open question 10 in the documentation plan).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.
