# Checks: NetBox adapter page

Page: `docs/docs/integrations/netbox.mdx` (236 lines). The walks cover every prose sentence outside
code blocks and MDX comments: 73 sentences and list items, plus the two tables (12 rows).

## Subject walk

Format: line, subject → verb, verdict. "Rewritten" names the earlier form.

1. L5 the NetBox adapter → reads. OK (automatic product behavior).
2. L5 a sync → can create and update. OK.
3. L6 it (the adapter) → reads. OK.
4. L7 (you) → choose. OK.
5. L7 NetBox → stays (system of record). OK, property.
6. L8 you → need. Rewritten from "Infrahub needs a current copy": Infrahub cannot need.
7. L8 you → move. OK.
8. L15 the adapter → is (a source only). Rewritten from "Version 1.0.1 of the adapter is … it sends": a version cannot send.
9. L15 it (the adapter) → sends, never writes. OK.
10. L16 validation → refuses. OK.
11. L21 you → need. OK.
12. L23 the Sync image → does not include. OK, property.
13. L23 an Adapter Manager or an administrator → installs. OK.
14. L35 the installed version → includes. OK, contains.
15. L35 the sync workers → need (nothing else). OK.
16. L36 `infrahub-sync adapters list` → shows. OK.
17. L36 you → can install. Rewritten from "Version 1.0.1 runs with Sync 3.0": a version cannot run.
18. L37 registration → reports. OK.
19. L38 a run → fails. OK.
20. L38 (you) → see. Rewritten from "Manage adapter versions describes installs": a page as actor.
21. L42 (fragment) a NetBox API token for an account. OK, label.
22. L43 a token with write disabled → is (enough). OK.
23. L43 the adapter → reads. OK.
24. L45 (fragment) network access. OK, label.
25. L47 the tested NetBox version → is. OK.
26. L47 other versions → are not tested, not excluded. OK.
27. L52 the source block → names. OK, property of the file.
28. L52 a stored credential → holds. OK.
29. L52 a Credential Manager or an administrator → creates. OK.
30. L53 the configuration → is registered. OK, passive with the actor in the previous clause.
31. L53 the command → asks, does not echo. OK.
32. L60 (you) → store. OK.
33. L60 a NetBox v2 token → starts with, contains. OK, property.
34. L60 NetBox 4.5 and later → creates. OK.
35. L61 (you) → do not add. OK.
36. L61 the adapter → adds (the header). OK; the header is set by `pynetbox`, which the adapter version includes.
37. L66 (you) → do not write. OK.
38. L66 validation → refuses. OK.
39. L67 (you) → see. Rewritten from "Store source credentials covers changing and deleting".
40. L96 the full example → maps. OK; a configuration maps endpoints to kinds (product usage, `schema_mapping`).
41. L100 the NetBox demo tutorial → shows how. Rewritten from "loads that schema and runs the example": a tutorial cannot load.
42. L110 the worker → fills. OK.
43. L110 validation → refuses. OK.
44. L111 the worker → connects. OK.
45. L111 its own environment → holds. OK.
46. L116 each `schema_mapping` entry → names. OK, property.
47. L118 a plugin endpoint → is. OK, definition.
48. L118 your NetBox instance → lists. OK.
49. L121 each field's `mapping` → is. OK, definition.
50. L121 this entry → maps. OK.
51. L151 a field with `reference` → uses, links. Rewritten from "takes the `id`" (verb walk); the field configuration is the subject of a definition of what it does at read time. Kept: a mapping field is the product's unit of behavior on `reference-to-other-models` in the schema mapping reference.
52. L152 the referenced entry → maps. OK.
53. L152 the peers of a list → are sorted. OK, passive; the adapter sorts (`adapter.py:175-178`, test `test_list_reference_resolves_every_peer_in_sorted_order`).
54. L154 a NetBox choice field → is (an object). OK.
55. L154 (you) → write. Rewritten from "`face.value` and `status.value` read its value": a path cannot read.
56. L155 a custom field → is (under `custom_fields`). OK.
57. L155 its path → is. OK.
58. L156 a sync → writes. Rewritten from "The adapter reads only the custom fields your mapping names": the adapter reads the whole record; what is limited is what the sync writes.
59. L157 NetBox → has; the schema collection → has. OK.
60. L157 a transform in the example → translates. Rewritten from "The example translates them": the transform is the actor.
61. L158 the example README → lists. OK, contains.
62. L159 (you) → change. OK.
63. L161 the schema mapping reference → has. OK, contains.
64. L167 the adapter → reads. Rewritten from "Every plan reads every record. Each plan and each sync reads all records": a plan cannot read.
65. L168 a plan of a large NetBox → takes as long as. OK, duration property.
66. L170 a list attribute → needs. OK, property.
67. L170 a field → cannot take. OK, property.
68. L171 the run → stops. OK.
69. L173 filtered peers → are left out. OK, passive; the adapter acts in the next sentence.
70. L173 a filter → removes. OK; a configured filter removes records (product usage, `filters`).
71. L174 the adapter → drops, keeps, logs. OK.
72. L175 the plan → can remove. OK; product usage ("the plan lists the device as a problem and leaves it out", example README lines 60–61).
73. L176 an existing link → stays unchanged. OK, state.
74. L177 a record → is left out. OK.
75. L178 the plan → leaves out (twice). OK, product usage as above.
76. L180 the read → continues. OK.
77. L181 the plan → keeps, lists. OK.
78. L183 a filtered peer kind → can be read. Rewritten from "The first lookup of a filtered peer reads its whole endpoint": a lookup cannot read.
79. L184 a record → refers to. OK.
80. L184 the adapter → reads (twice). OK.
81. L186 the example → names. OK; the configuration names each namespace (property of the mapping).
82. L187 two VRFs → produce. Rewritten from "give" (verb walk).
83. L187 the run → fails. OK.
84. L188 (you) → key. OK.
85. L189 the schema mapping reference → shows. OK, contains.
86. L194 (you) → see. Rewritten from "The example README describes …".
87. L213 a misspelled endpoint → passes validation. OK, property.
88. L213 the run → fails; NetBox → answers. OK.
89. L218 (you) → request. OK.
90. L225 NetBox → returns; the address and the token → work; the problem → is. Rewritten from "A JSON list of sites confirms … and leaves the configuration as the place to look".
91. L230–236 Related pages entries: link label, then an imperative or noun phrase. OK.

Tables:

- Settings table, 2 rows: `url` "It starts with … holds no …" (property, OK); `verify_ssl` "Check the NetBox TLS certificate" (setting purpose, OK), "the adapter skips the check" (OK), "the deployment trusts" (OK).
- Troubleshooting table, 10 rows: symptom column ("Registration reports", "A run fails", "Validation reports", "The plan lists") all OK; cause column ("No version … is active", "The run cannot load", "NetBox answered 401", "The workers do not trust … or cannot reach") OK; action column imperatives OK.

Count: 91 entries covering 73 sentences and list items (several entries split one sentence by clause), plus 12 table rows. Rewritten: 15 (entries 6, 8, 17, 20, 39, 41, 51, 55, 58, 60, 64, 78, 82, 86, 90).

## Verb walk

Non-technical verbs and expressions in the prose, with the decision.

| Line | Verb or expression | Decision |
| --- | --- | --- |
| 5 | reads | Literal. Keep. |
| 7 | stays the system of record | Literal; "system of record" is the guides' term (`netbox-nautobot-side-by-side.mdx:21`). Keep. |
| 8 | need a current copy | Literal. Keep. |
| 8 | move from NetBox to Infrahub | Literal; the migrate guide's verb. Keep. |
| 15 | sends, writes | Literal. Keep. |
| 16 | refuses | Product's verb (`credentials.mdx`, `managing-adapters.mdx`). Keep. |
| 23 | include | Literal (contains). Keep. |
| 35 | need nothing else | Literal. Keep. |
| 36 | shows | Literal. Keep. |
| 37 | reports | Product's verb for validation findings. Keep. |
| 43 | is enough | Literal. Keep. |
| 45 | reach | Literal (network reachability; `netbox-to-existing-infrahub.mdx:22-24`). Keep. |
| 52 | names, holds | Product's verbs (`credentials.mdx:8, 79`). Keep. |
| 53 | asks, echo | Product's verbs (`credentials.mdx:105-106`). Keep. |
| 60 | starts with, contains | Literal. Keep. |
| 61 | adds | Literal. Keep. |
| 98 | maps | Product's verb. Keep. |
| 100 | shows how to load | Literal. Keep. |
| 110 | fills | Literal; same verb as `credentials.mdx:151`. Keep. |
| 111 | connects | Literal. Keep. |
| 111 | whatever its own environment holds | Literal. Keep. |
| 118 | lists | Literal. Keep. |
| 151 | takes the `id` | Replaced with "uses the `id`": "take" in a non-first meaning. |
| 152 | links the node to the peer | Literal; Infrahub term. Keep. |
| 157 | translates | Literal; the example README's verb. Keep. |
| 159 | change the pairs | Literal. Keep. |
| 162 | has more patterns | Literal (contains). Keep. |
| 168 | takes as long as | Literal (duration). Keep. |
| 168 | little has changed | Replaced with "few records have changed", to name what changes. |
| 170 | cannot take a plain `mapping` | Literal enough: a field accepts a key. Keep. |
| 171 | stops | Literal. Keep. |
| 173 | left out | The product's phrase (`runs plan --left-out`, example README lines 84–92). Keep. |
| 174 | drops references | Literal (removes). Keep. |
| 174 | logs a warning | Literal. Keep. |
| 176 | stays unchanged | Literal. Keep. |
| 180 | continues | Literal. Keep. |
| 184 | refers to | Literal. Keep. |
| 184 | tell a filtered peer from a missing one | Literal (distinguish). Keep. |
| 185 | when that kind's turn comes | Replaced with "when it reads that kind": idiom. |
| 187 | give the same namespace | Replaced with "produce the same namespace record". |
| 188 | key the namespace on | The schema mapping reference's own heading ("Key the namespace on the VRF ID"). Keep. |
| 213 | passes validation | Literal. Keep. |
| 213 | answers | Literal (HTTP answer); the docs use it for API answers. Keep. |
| 218 | tell a NetBox problem from a Sync problem | Literal. Keep. |
| 225 | confirms … leaves the configuration as the place to look | Replaced: figurative. Now "the address and the token work, and the problem is in the sync configuration". |

Count: 45 verbs and expressions listed; 5 replaced (lines 151, 168, 185, 187, 225).

## Facts checked against the source in the final text

Each claim with its source. Adapter files are at `opsmill/infrahub-sync-adapters` `origin/main` `ed49176` (`adapters/netbox/`); Sync files at `72e373027`.

- Source role only, `adapter-role-mismatch`: `infrahub-sync-adapter.json:6-8`; `infrahub_sync/configuration/validation.py:65, 464-474`.
- Version 1.0.1, Sync `>=3.0.0a1,<4`: `infrahub-sync-adapter.json:4-5`.
- Image does not include the adapter; Adapter Manager or administrator installs: `managing-adapters.mdx:5-15, 27-32`; `changelog/+netbox-adapter-file-only.removed.md`.
- Install commands: `managing-adapters.mdx:252-256`; tag form `netbox/v1.0.1` follows `reference/sync-http-api.mdx:542, 769` (TODO comment left for the tag name).
- `pynetbox` in the lock: `pyproject.toml:9-13`; `uv.lock:610-627`.
- `missing-adapter`, `adapter-not-installed`: `validation.py:72, 595`; `managing-adapters.mdx:444-446`.
- Write-disabled token is enough: NetBox REST API docs, "Restricting Write Operations"; the adapter calls only `endpoint.all()` and `endpoint.filter()` (`adapter.py:88, 103, 115`).
- Tested versions 4.6.10 and 1.10.6, others not excluded: `deploy/install/platforms-and-limits.mdx:28-38`.
- Credential field `token`; Credential Manager: `infrahub-sync-adapter.json:14-21`; `credentials.mdx:5-7, 47-52, 90-92, 105-110`.
- v2 token format, no `Bearer` prefix: `get-started/netbox-to-existing-infrahub.mdx:62-63`; `tutorials/netbox-demo-to-infrahub.mdx:166`; pynetbox `core/query.py:355-364` (7.8.0, the locked version).
- `inline-credential-value`, `undeclared-setting`, URL findings: `validation.py:255-340`.
- `verify_ssl` default and private CA behavior: `adapter.py:44, 52-54`; `infrahub_sync/adapters/utils.py:11-30`; `deploy/install/private-ca.mdx:55-60`.
- Worker uses the registered `url`: `adapters/netbox/tests/test_netbox_client_settings.py:1-7, 40-47`; `infrahub_sync/configuration/credentials.py:61-67`.
- Endpoint paths, plugins, apps: `adapter.py:69-71`; `infrahub_sync/adapters/endpoint_records.py:19-32`; pynetbox `core/api.py:137-147`, `core/app.py:82-83, 166-167`.
- 22 endpoints in the example: `examples/netbox_to_infrahub/sync-configuration.yml` (22 `schema_mapping` entries).
- Device entry excerpt: `sync-configuration.yml:232-285` (fields shortened; every kept field and filter is in the file).
- References use the NetBox `id`, lists sorted: `adapter.py:160-178`; `test_netbox_reference_conversion.py:216-240`.
- Custom fields under `custom_fields`, written only when named: NetBox REST API docs (record example with `custom_fields`); `infrahub_sync/adapters/utils.py:65-80`; `guides/migrate-from-netbox-nautobot.mdx:271`.
- Device status translation: `examples/netbox_to_infrahub/README.md:43-66`.
- Full read for every plan and sync: `infrahub_sync/service/flow.py:520`; `reference/incremental-extraction.mdx:14-25`; pynetbox `core/query.py:514-552`.
- List attribute error: `adapter.py:157-159`.
- Filtered peers: `test_netbox_filtered_references.py:166-198, 214-224, 297-342`; `infrahub_sync/adapters/references.py:8-20`.
- Required peers left out; optional peer kept with a problem: `test_netbox_filtered_references.py:200-252`; `infrahub_sync/plan/problems.py:82-88, 430-451`.
- Filtered peer kind read twice: `adapter.py:117-139`.
- Same-name VRFs: `test_netbox_namespace_identity.py:1-16, 240-256`.
- Failure types `token_rejected`, `permission_missing`, TLS, timeout, unreachable: `infrahub_sync/service/failure_cause.py:199-200, 252-270`; `reference/sync-http-api.mdx:1938`.
- `credentials set`: `credentials.mdx:50`.
- `curl` check header: NetBox REST API docs, "Authenticating to the API".

## Round 3 changes: subject and verb walks of the new or rewritten sentences

Subjects and verbs (9 sentences and table cells):

1. "An administrator records the OpsMill adapter repository ... once" — administrator / records. OK.
2. "an Adapter Manager or an administrator then installs a version" — Adapter Manager / installs. OK.
3. "both steps are on the 'Adapters' page" — steps / are (state). OK.
4. "select **New credential**" — imperative, reader. OK.
5. "shortened to six fields ... maps devices" — entry / maps (a mapping entry maps). OK.
6. "The adapter declares incremental extraction" — adapter / declares. OK.
7. "the Sync service does not use it yet" — service / uses. OK.
8. "The sync fails with ... which names the kind" — sync / fails; failure type / names (a record names). OK.
9. "The adapter keeps the first and refuses the second, and the plan lists one problem ... leaves both out" — adapter / keeps, refuses; plan / lists, leaves out. OK.
10. Table cell: "The record holds the class of the error and not its text" — record / holds. OK.

Count: 10 entries, 0 rewritten.

Verbs and expressions listed: records, installs, declares, refuses, leaves out, names, holds, raises. 8 listed, 0 replaced ("raises" is the Python term for an exception).

Facts checked in the final text: see "Round 3" in `integrations-netbox.md` for sources.
