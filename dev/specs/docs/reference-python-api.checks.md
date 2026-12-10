# Checks: Python client reference

## Subject walk (sentences with a subject, tables excluded: 34)

All walked. Decisions: "`SyncClient` is the Python client" (definition); "Each method sends one request" (a method sends: acceptable, a client method performs a call); "The client does not open ..." (client acts); "`list_*` returns one page" (a method returns); "A method with an `idempotency_key` argument sends it" (changed to "A method with an `idempotency_key` argument sends the key as ..."); "A state ... keeps the wait going" (changed to "The client keeps waiting while the state is unknown and not final"); "An exception holds fixed text" (fine); "A `KeyboardInterrupt` stops the wait" (an exception stops: fine); "A plan or a verify that finished earlier does not make a later apply look complete" (a plan cannot make: changed to "The client does not treat a plan or a verify that finished earlier as the result of a later apply"); "Request type is a model" (definition).

## Verb walk (non-technical verbs: 10)

follows (literal: polls the run), keeps (literal), stays (the revision stays: literal), passes through unchanged (changed to "is raised unchanged"), ends (the refusal: literal), leaves out (literal), reads (literal), holds (the model holds fields: replaced with "has"), builds (literal), looks complete (replaced, see above).
