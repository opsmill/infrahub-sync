# Checks: HTTP API reference

The walks cover the prose written or changed for this commit (the introduction, the pointer in "Accounts and API tokens", the "Related" list and the edited sentences). The retained route sections were not walked.

## Subject walk (13 sentences)

| Sentence | Subject | Verb | Result |
|---|---|---|---|
| The Sync HTTP API is the interface that ... call | The Sync HTTP API | is | definition |
| This page lists what each route accepts, returns and refuses | This page | lists | a page cannot list: changed to "Each entry below gives what a route accepts, returns and refuses" (see edit) |
| Every route is below `/api` | Every route | is | fine |
| The service serves interactive documentation | The service | serves | fine |
| The root of the address serves the web interface | The root | serves | the service serves it at the root: changed |
| A script that calls the API adds `/api` | A script | adds | fine |
| The CLI adds it itself | The CLI | adds | fine |
| A request sends an API token | A request | sends | a client sends: changed to "A client sends" |
| The examples ... use the variables | The examples | use | fine as a plain description |
| The Glossary defines ... | The Glossary | defines | fine |
| The rules ... come first | The rules | come | changed to "This page gives the rules ... first" |
| The route groups follow | The route groups | follow | fine |
| Three settings define it | Three settings | define | fine |

## Verb walk (7 verbs)

lists (changed), serves (literal), adds (literal), sends (literal), follow (literal order), defines (literal), come first (changed).

## Round 2 walks (prose written or changed in this round)

Subject walk (12 sentences): "The word `interrupted` ... is the execution verdict" (word, is: fine); "The run's phase is `<stage>-interrupted` when ..." (phase, is: fine); "Whether a run can be resumed follows `reconciliation_required`" (a state, follows: fine, literal); "The worker stores a saved plan as a checkpoint" (worker, stores: fine); "A plan whose checkpoint is larger is refused" (plan, is refused: the service refuses it; passive, actor is the plan stage in the same sentence, kept); "The server does not reject a client" (server, reject: fine); "The CLI and the Python client read this route and refuse" (fine); "Each also takes `expected_checksum`" (route, takes: fine); "`GET /configs` and ... take no `offset`" (routes, take: fine); "the service ignores it" (service, ignores: fine); "a run whose resume ends this way keeps its interrupted write" (run, keeps: fine); table row "Another writer held the guard for the whole deadline of 30 seconds" (writer, held: fine). 0 rewritten.

Verb walk (9 verbs): follows (literal: depends on), stores, refused, reject, read, refuse, takes, ignores, keeps (literal: retains). 0 replaced.
