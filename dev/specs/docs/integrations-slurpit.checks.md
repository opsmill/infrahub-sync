# Checks: `docs/docs/integrations/slurpit.mdx`

Walks over every sentence of the rewritten page, including table cells that are sentences, as
`02-workflow/step-4-create-files.md` and `01-principles/checking-prose.md` require. Format:
subject → verb → can the subject perform the verb.

## Subject walk (50 sentences)

Opening

1. The Slurp’it adapter → reads, gives → yes (adapter code reads through the SDK).
2. Your sync configuration → maps → yes (the mapping is in the configuration; the reader writes it).
3. Infrahub → holds → yes (property).
4. Slurp’it → collects, discovered → yes (the vendor tool collects).

What the adapter reads

1. The adapter → reads → yes.
2. Each sync → reads → yes (a sync is the operation that reads).
3. The adapter → does not read → yes.
4. The example sync configuration → maps → acceptable: a configuration states a mapping (property). Kept.

Direction

1. Version 1.0.1 of the adapter → declares → acceptable: the declaration file of that version states
   the role. Kept; "declares" is the term of the declaration file.
2. registration → refuses → yes (the Sync API's registration check).

Requirements

1. The Sync image → does not include → yes (property).
2. An administrator → records (the repository as an adapter source) → yes.
3. An Adapter Manager or an administrator → installs → yes (added in the Step 9 audit).
3. registration → refuses → yes.
4. Each sync worker → installs → yes.
5. You → do not build → yes.
6. The sync workers → must reach → yes.
7. Each `planning_results.<slug>` mapping → reads → rewritten? A mapping entry does not read; the
   adapter reads for it. Kept: in this product "a mapping reads" is used for the entry's source
   (`overview.mdx`, `schema-mapping.mdx`); flagged for review.
8. `filter_networks` → reads → acceptable: it names an adapter method that reads (`adapter.py` 172).
9. OpsMill → publishes → yes.
10. (imperative) Load → reader → yes.
11. Registering a sync configuration → does not load → yes (an operation; it does not perform a load).

The fields of the stored credential

1. The adapter → needs → yes.
2. The worker → passes → yes.
3. A Credential Manager or an administrator → creates → yes.
4. The command → asks, does not display → yes.
5. Store source credentials (page) → describes → acceptable for a link sentence; a page describes
   content. Kept.

Example sync configuration

1. The source block → names → yes (property of the file).
2. The full sync configuration → is → yes.

Settings

1. `url` cell → It must be → yes.
2. `verify_ssl` cell → the SDK checks → yes; imperative "Set" → reader.
3. The API key → comes from → acceptable: states where the value is taken from.
4. Registration → refuses → yes.
5. The SDK → waits → yes.
6. No setting → changes → yes.

Example mapping

1. Each entry → names → yes.
2. The adapter → refuses → yes.
3. a mapping → cannot call → see Requirements 7; kept.
4. This entry → maps → yes (property).
5. `brand`, ... → refer to → yes.
6. A planning entry → uses → yes.
7. Identifiers, filters, transforms and references → work → yes; page → describes → kept.

Limits

1. Addresses → get → acceptable (state); `filter_interfaces` → matches → names the adapter method; yes.
2. the addresses → have no → yes.
3. infrahub-sync → computes → yes.
4. the adapter → leaves out (twice) → yes.
5. The adapter → logs → yes.
6. A `static` value → is not written → passive; the writer is the adapter. Kept: the reader's
   question is whether the value reaches Infrahub.
7. The sync → fails → yes.
8. The plan → records; apply → never runs → yes (Sync's own wording in `running-a-sync.mdx`).
9. Each sync → reads → yes.
10. the Slurp’it SDK → trusts → yes.

Troubleshooting (cells) and Related pages: each cause cell names a condition (state), each "What to
change" cell is an imperative. No subject that cannot perform its verb.

Result: 50 sentences listed; 0 rewritten for an actor problem; 3 kept and flagged for review
(Requirements 7, Example mapping 3: "a mapping reads/calls"; Limits 6: passive).

## Verb walk (non-technical verbs and expressions, 25)

| Verb or expression | Sentence | Literal meaning holds? | Action |
| --- | --- | --- | --- |
| reads | adapter reads devices | yes | keep |
| gives | gives them to a sync as source records | yes, hands over | keep |
| collects | Slurp’it collects from your network | yes | keep |
| maps | configuration maps records to nodes | product term | keep |
| holds | Infrahub holds the devices | yes | keep |
| discovered | Slurp’it discovered | vendor term | keep |
| declares | version declares the source role | product term (declaration file) | keep |
| refuses | registration refuses | product term | keep |
| include | image does not include | yes | keep |
| installs | worker installs the SDK | yes | keep |
| reach | workers must reach that address | network sense | keep |
| publishes | OpsMill publishes an example schema | yes | keep |
| passes | worker passes the value | yes | keep |
| asks | command asks for the API key | yes, prompts | keep |
| names | block names the adapter | yes | keep |
| waits | SDK waits 30 seconds | yes | keep |
| leaves out | adapter leaves out the record | yes | keep |
| matches | matches each address against prefixes | yes | keep |
| taken from | `prefix` and `vrf` taken from | yes | keep |
| refer to | fields refer to nodes | yes | keep |
| work | references work as described | yes | keep |
| stay | nodes stay in Infrahub | yes | keep |
| runs | apply never runs it | product wording | keep |
| comes from | API key comes from the stored credential | yes | keep |
| records | administrator records the repository as an adapter source | product term (`managing-adapters.mdx` "Record an adapter source") | keep |

Replaced while drafting: "carries" (from the V2 page, "the Sync image carries no adapter") →
"does not include"; "fills" (current page, "the worker fills `api_key`") → "passes that value".

## Naturalness read

Read through once. Sections open differently: definition (opening), list (reads), product behavior
(direction), list (requirements), statement of need (credential), statement of content (example),
table (settings), instruction-like statement (mapping), bold rules (limits), table (troubleshooting).

## Absence questions

- Situation named: the opening says what the reader holds in Infrahub at the end; no source names a
  team situation beyond that (outline open question 12).
- Every `##` opener says what the section is for: yes.
- The reader can decide: whether the adapter reads their data, what to install, which plannings must
  exist, and what to change for each error.
