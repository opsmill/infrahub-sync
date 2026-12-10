# Checks: Schema mapping reference

## Subject walk (sentences with a subject, tables excluded: 38)

| Sentence | Subject | Verb | Result |
|---|---|---|---|
| The `schema_mapping` list says how records become nodes | The list | says | a list cannot say: changed to "The `schema_mapping` list defines how..." |
| Each entry maps one kind | Each entry | maps | a declaration maps; kept as definition |
| `name` is the name | `name` | is | fine |
| mapping is the path that the source adapter uses | `mapping` | is | fine |
| Its form depends on the adapter | Its form | depends | fine |
| `static` sets a field | `static` | sets | an option sets a value; property, fine |
| `reference` marks a field | `reference` | marks | fine |
| Infrahub Sync computes / writes / checks / refuses | Infrahub Sync | ... | automatic behavior, fine |
| Planning looks up the loaded nodes | Planning | looks up | an activity of Infrahub Sync: changed to "When Infrahub Sync plans, it looks up..." |
| A relationship ... fails planning | A relationship | fails | changed to "Planning fails for a relationship with peers..." |
| A missing peer also fails planning | A missing peer | fails | changed to "Planning also fails when a peer is missing and..." |
| Mapping both ... can produce duplicate matches | Mapping both | can produce | fine |
| Planning refuses these ambiguous matches | Planning | refuses | changed to "Infrahub Sync refuses these ambiguous matches when it plans" |
| The error contains ... and names the fields | The error | contains, names | fine |
| This entry reads only the devices | This entry | reads | an entry does not read: changed to "Infrahub Sync reads only the devices... for this entry" |
| A filter excludes the other records | A filter | excludes | property of a filter, fine |
| Expressions run in a Jinja2 sandbox | Expressions | run | fine |
| An expression can read / use / call | An expression | can | fine |
| Registering a sync configuration checks the syntax | Registering | checks | changed to "Registration checks the syntax" |

## Verb walk (non-technical verbs: 11)

keeps (kept for NetBox adapters keep values: replaced with "preserve"? "keep" is literal), drop (literal), marks (a field as a relationship: literal enough), points to (replaced with "refers to"), break a cycle (kept: the term matches config page), reads (literal), identifies (literal), turns each VRF name into (replaced with "converts"), lands (not used), stays (literal), appear (a record does not appear: literal).
