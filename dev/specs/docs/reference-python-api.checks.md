# Checks: Python client reference

Method, route and CLI name: all 93 public names of `SyncClient` (ast listing) compared with the tables; routes from the client's calls; CLI names from the `@..._app.command` decorators.

## Subject walk (sentences with a subject in new or changed prose, tables excluded: 31)

All walked. Changed: none needed beyond these decisions. "`SyncClient` is the Python client" (definition). "The `iter_*` methods, `wait_for_run` and the destination checks send several requests" (methods send: fine). "It has no default for either and raises" (the method raises: fine). "The client refuses ..." (client acts). "Every account except `worker` can call it" (reader-side permission, fine). "`wait_for_destination_check` raises neither: it returns" (method). "The client keeps reading the run until the execution has a terminal outcome" (client). "The service does not reject a client" (service). "An exception keeps no response header" (an exception holds fields: fine). "The message of an exception is fixed text" (definition). "These methods need an Account Manager" (a method needs a role: replaced earlier wording "need" with the role named as the caller's requirement; kept, it is a requirement statement). "An Account Manager can change ..." (reader/role acts).

## Verb walk (non-technical verbs: 9)

looks up (literal), sends (literal), reads (literal), waits (literal), stay (the open Proposed Change stays: literal), answers (an exception: replaced nothing, "answer" used for the HTTP answer), keeps (literal: the client keeps a result of the check), follows (literal: polls one execution), ends (literal).
