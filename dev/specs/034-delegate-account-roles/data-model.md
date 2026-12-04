# Product data and transitions

| Record | Identity and fields | Invariants |
| --- | --- | --- |
| Account | Existing stable ID, administrator flag, disabled/deleted state | Admin bootstrap stays recoverable. Worker receives zero human roles. New human accounts start empty. |
| Account role | Account ID plus one ordinary role key, unique together | Effective rights are the union of assigned roles. Administrator expands to all human actions and remains a protected promotion. Unknown keys rejected. |
| Grant request | ID, requester ID, target ID, role, requested change, state, created time, decider and decision time | Pending is inert. Exactly one terminal decision. Decisions bind to immutable IDs. Scope list queries to requester or decision-maker. |
| Schedule | Existing ID, owner, revision, state/reason, operation (plan or sync) | Owner is the enabling actor. Existing rows default to sync. Record a permission-lost reason for a paused schedule. |
| Write admission | Existing run/stage and mutation receipt or stage-linked immutable authorizing account ID | Record the human responsible for each write separately from the plan creator and internal system actor. Refuse automatic continuation if legacy evidence cannot establish the writer. |
| Audit event | Existing stable actor, target and operation records | Couple accepted grants, declines, schedule pauses and successful write decisions to their transaction. Render public names through the existing deleted-account formatter. |

## Migration and concurrency

In the existing store initialization path on both engines, introduce role and request storage, indexes on subject and pending state, and a durable feature migration marker. In one serialized migration, add Viewer to pre-existing live human non-admins, skip the protected worker and administrators, preserve disabled human accounts' Viewer for later re-enable, and record completion. A clean store marks migration complete before account creation. Run the migration twice in tests including explicit removal of Viewer between runs.

Lock subject, requester and decision-maker account rows in stable ID order for the role decision and re-read their status and current roles. On SQLite use the store's serializing write transaction. On PostgreSQL serialize role/identity mutations on account rows, including inserts into the role relation. Bind request body, actor and operation to an idempotency key. A repeat with identical input returns the recorded outcome only to a currently authorized caller. A changed body conflicts.

Transitions are pending to approved or declined. Deny acting on stale, disabled or deleted participants. A stale request requires a new request if its desired change no longer applies. Check self and protected-account rules on creation and decision. Revocation of the requester's Account Manager role prevents approval of an old request. Make role change and event one commit; a duplicate approval cannot apply the grant twice.

Use schedule revision compare-and-set with the owner permission decision and missed-start/paused event. Recheck queued work at release. For active writes, the durable write admission is the boundary: once an authorized stage is running it may finish. Manual or automatic continuation creates a fresh admission using the current operator's or recorded writer's rights respectively.

The account additionally records the ID of a delegated manager who set its current sign-in material (credential custody). If that account has disappeared or lost rights, treat its effective set as empty. A trusted administrator can complete independent handoff; replace the password and revoke every prior token/session in the same store transaction. Serialize handoff with sign-in and token issuance so obsolete credentials cannot create a usable successor. Check custody on every grant and administrator promotion. A pending stage stores its authorizing account through worker claim. A successful claim commits current-authorization evidence and the running transition atomically with respect to role changes.
