# Checks: Sync configuration reference

## Subject walk (sentences with a subject, tables excluded: 31)

All subjects were walked. Results that needed a decision:

| Sentence | Subject | Verb | Result |
|---|---|---|---|
| A sync configuration is the YAML or JSON file ... | A sync configuration | is | definition, fine |
| The file contains no credential value | The file | contains | fine |
| `order` lists the kinds | `order` | lists | a field holds a list; acceptable as a definition |
| Leave it out: Infrahub Sync computes the order | Infrahub Sync | computes | automatic behavior, fine |
| A kind that references itself adds no ordering rule | A kind | adds | a kind adds no rule: changed to "A kind that references itself needs no ordering rule" |
| A cycle made only of references ... is an error | A cycle | is | fine |
| A reference ... waits for every mapped concrete kind | A reference | waits | cannot wait: changed to "Infrahub Sync writes a kind that references a generic kind after every mapped concrete kind" |
| The worker connects / fills / receives / reads | The worker | connect... | fine |
| An environment variable ... does not replace it | An environment variable | replace | fine as a negation of a property |
| A `store` block is refused | A `store` block | is refused | passive, actor is registration; fine |
| Each name must be a flag | Each name | must be | fine |
| A saved plan ... must be created again | A saved plan | must be created | fine |
| the schema fingerprint of the plan includes | the fingerprint | includes | fine |
| A sync writes the operations of a plan in that order | A sync | writes | fine |

## Verb walk (non-technical verbs: 9)

waits (replaced, see above); drops (the optional references in the cycle; literal for removing); stays (stays required, stays unset: literal); carries (a setting that carries a credential: replaced with "holds"); registers (literal); fills (the worker fills: replaced with "sets"); replaces (literal); leave out (literal); change (literal).
