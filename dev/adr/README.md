# Decision records

MADR-format decision records. Name each file `nnnn-title.md`: a zero-padded 4-digit
sequence and a lowercase kebab-case title, no `adr-` prefix, for example `0001-use-uv.md`.

## Current records

- [0001 — Saved plan artifact format](0001-saved-plan-artifact-format.md) — the manifest and
  canonical-JSON operations a run records, the commit point, the checksum, derived operation
  identifiers, and recursive peer references.
- [0002 — The destination planned-write surface is a Protocol](0002-planned-write-destination-protocol.md)
  — the typed boundary a saved-plan apply writes through, and the member-presence-only limit of
  the runtime check. Follow-up of 2026-12-08: the peer resolver Protocol that names no adapter.
- [0003 — The replace-set flush is a targeted relationship write](0003-replace-set-flush-is-a-targeted-relationship-write.md)
  — **superseded by 0012** — why no whole-node re-render can flush a reconciled peer set, and the
  live test that pins the destination's replace semantics.
- [0004 — Deletes are recorded but never executed](0004-deletes-are-recorded-but-never-executed.md)
  — the delete contract and the rule that a plan may only record what it can know.
- [0005 — Translate run failures only at the remote boundary](0005-translate-run-failures-only-at-the-remote-boundary.md)
  — **partly superseded by 0061** — how the shared execution surface gains typed sanitized failures without changing CLI
  behaviour.
- [0006 — Resolve remote configurations file by file](0006-resolve-remote-configurations-file-by-file.md)
  — **superseded by 0061** — why the remote surface walks the configuration directory tolerantly instead of reusing
  the eager CLI lookup.
- [0007 — A canonical plan fingerprint is the equivalence oracle between run paths](0007-canonical-plan-fingerprint-as-equivalence-oracle.md)
  — **superseded by 0061** — how "the remote path produced the same plan" becomes a testable claim.
- [0008 — Declare Redis directly instead of using the diffsync extra](0008-declare-redis-directly-instead-of-the-diffsync-extra.md)
  — **superseded by 0044** — the dependency conflict that forced a base declaration change, and
  why the floor is permissive.
- [0009 — Optional integrations live in their own package and are proven absent in CI](0009-optional-integrations-live-in-their-own-package.md)
  — the import boundary for an optional integration and the three mechanisms that enforce it. Its amendment of
  2026-12-16 records that `infrahub_sync/service/` imports Prefect too, and the current CI legs.
- [0010 — A managed write holds one configuration guard and ends in a verdict, not a retry](0010-a-managed-write-ends-in-a-verdict-not-a-retry.md)
  — **partly superseded by 0027** — how a configuration's writes are serialized, why the
  ownership boundary is required rather than optional, and why an uncertain write is terminal
  evidence instead of a retry.
- [0011 — Internal run bundles are private, uncompressed, and never redacted](0011-internal-run-bundles-are-private-and-byte-stable.md)
  — why stage handoff state is a second artifact class, why its bytes are byte-stable and
  exempt from redaction, and how an untrusted archive is bounded and validated. Its amendment of 2026-12-24
  raises the size limit from 64 MiB to 128 MiB.
- [0012 — The convergent upsert is the replace-set write](0012-the-convergent-upsert-is-the-replace-set-write.md)
  — **superseded by 0075** — why the targeted relationship flush was deleted, what the live shrink test now pins on the
  Upsert mutation, and the escalation that is unchanged. Supersedes 0003. **Partly amended by 0074.**
- [0013 — Writes are keyed by a recorded id and a complete human-friendly ID](0013-writes-are-keyed-by-recorded-id-and-complete-hfid.md)
  — why the private-render gate was retired, how an update is keyed by an id recorded at plan
  time and a create by proving its own payload, and what plan format 3 carries. Closes AD067.
- [0014 — V3 writes through saved-plan apply](0014-v3-writes-through-saved-plan-apply.md)
  — why the direct DiffSync write path is removed from v3. Follow-up of 2026-12-08: writes to destinations
  other than Infrahub, see 0072.
- [0015 — Images publish to Harbor through one reusable workflow](0015-images-publish-to-harbor-through-one-reusable-workflow.md)
  — why the artifact handoff became a Harbor build-and-push workflow, how a tag waits for every
  platform's smoke test, and when `latest` moves.
- [0016 — The Compose deployment is one tag-pinned file](0016-the-compose-deployment-is-one-tag-pinned-file.md)
  — **partly superseded by 0059** — why the wrapper and digest binding became a root `docker-compose.yml` pinned by the
  release commit, and what was given up.
- [0019 — Prefect is an internal component of Sync](0019-prefect-is-an-internal-component-of-sync.md)
  — why Sync runs its own Prefect server and PostgreSQL server instead of Infrahub's task
  manager and `task-manager-db`, and what that costs.
- [0020 — Records with problems are left out of a plan, counted, and confirmed at apply](0020-records-with-problems-are-left-out-of-a-plan.md)
  — why a plan finds every problem in one pass, leaves out the records with a
  problem and the records that depend on them, keeps records through optional relationships,
  withholds the deletes of a kind it cannot match, and asks for a confirmation at apply.
- [0021 — A run's failure record holds a structured cause built from allowlisted fields](0021-a-failure-record-holds-a-structured-cause.md)
  — why a failed run records a failure type, the system involved and
  Infrahub's own message of a rejected write. Its amendment of 2026-12-09 adds two texts of another system,
  redacted and capped: `destination_response`, the start of the answer of a destination other than Infrahub to a
  refused write, and Pydantic's message of a failed read for an allow-list of error types. No other error text
  is recorded.
- [0022 — Saved plan format 4 holds the plan report](0022-saved-plan-format-4.md)
  — the report file and the manifest's `report` record, how the plan checksum
  binds the left-out count the apply checks, and why formats 2 and 3 can no longer be applied.
- [0024 — Prefect shows a Sync stage's outcome only after the run record stores it](0024-prefect-surfaces-follow-the-stored-run-record.md)
  — why a stage's last log line and run summary artifact are written after the outcome is
  stored, where their outcome and next action come from, what the artifact may contain, and
  why a recorded verdict is the reported state.
- [0025 — A warm source read admits its changed records and reads a kind in full after a problem](0025-a-warm-source-read-admits-changed-records.md)
  — why the source snapshot stores the source record ID and a completeness
  marker, and why a kind with a problem is read in full, so a warm read reports the problems
  of a full read.
- [0026 — The Compose deployment takes an external object store, adapter credentials and CA certificates from `.env`](0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md)
  — **partly superseded by 0057, amended by 0077** — why the bundled store is scaled to zero to leave it out, why the worker receives a fixed
  list of credential variables, and why the CA directory is the one read-only shared mount.
- [0027 — An interrupted apply resumes from its saved position](0027-an-interrupted-apply-resumes-from-its-saved-position.md)
  — **amended by 0056, 0071 and 0075** — why an apply saves a progress marker, why `verify` is admitted on an
  interrupted run and reports each uncertain operation, and why a resume on the same run clears
  `reconciliation_required`. Partly supersedes 0010.
- [0028 — The bundled object store runs from the Silo image](0028-the-bundled-object-store-runs-from-the-silo-image.md)
  — **amended by 0077** — why every Sync Compose stack runs the object store from a pinned `pgsty/silo` release, the
  standard variant, and why the volume repair step stays.
- [0029 — The development stack is one Compose file with profiles, run by one `dev` namespace](0029-the-development-stack-is-one-compose-file-with-profiles.md)
  — **amended by 0071 and 0077** — why the preview stack was merged into one file with `sync` and `infrahub` profiles, why the
  tasks read settings from the resolved Compose file, and when the image rebuilds. Its amendment of 2026-12-16 records
  the `demo` preset and the path `development/Dockerfile`.
- [0030 — The end-to-end test class inherits Infrahub's, and the Prefect pins move together](0030-the-end-to-end-test-class-inherits-infrahubs.md)
  — why `TestInfrahubSyncDocker` inherits `TestInfrahubDocker`, and why the `prefect` and
  `prefect-client` pins must name one version.
- [0031 — An import writes as the account of its token, and sets an owner only on values it creates](0031-an-import-writes-as-the-account-of-its-token.md)
  — why the import account comes from the API token, why a missing named source or owner stops
  the run, why an apply refuses a plan made with another account, and why an update sets the
  owner only on the relationship edges it adds.
- [0032 — The run, configuration and version lists page with a cursor and read only the product store](0032-run-and-configuration-lists-page-with-a-cursor.md)
  — why the three lists page by position in a fixed order and not by offset, why a cursor is
  valid only for its list and filters, and why every value a list shows or filters on is stored
  in a column.
- [0033 — An event is saved in the same transaction as the decision it records](0033-an-event-is-saved-in-the-transaction-of-its-decision.md)
  — **amended by 0071** — why the event of an accepted request or a stage result is saved by the store call that saves
  the answer or the result, which events are saved by a call of their own, and how events are
  typed, related to resources and paged.
- [0034 — A run's log is read from Prefect through the Sync API and holds only the lines that Sync wrote](0034-a-run-log-is-read-from-prefect-through-the-sync-api.md)
  — why Sync keeps no copy of a run's log, how a line that Sync wrote is told from a line of
  Prefect's engine, and why a recognized failure ends the flow run with a returned `Failed` state.
- [0035 — The engine reports each side's read to an optional observer, and the Sync API derives the read state it returns](0035-the-engine-reports-each-sides-read-to-an-optional-observer.md)
  — why `Potenda._load_side` reports a read to an observer that only the worker sets, why each
  side has its own column on the execution's row, and why the returned state is derived when the
  run is read.
- [0036 — `verify` runs every pre-write check of `apply` through one shared gate](0036-verify-runs-every-pre-write-check-of-apply-through-one-shared-gate.md)
  — **amended by 0071** — why `verify` contacts the destination, why `apply` and `verify` call `Potenda.check_plan`,
  and which named checks a `verify` reports.
- [0037 — An approval is a record on the run that the Sync API stores, and one service setting makes it required](0037-an-approval-is-a-record-on-the-run.md)
  — **superseded by 0071** — why an approval was four columns of the run and not a phase, why the
  Sync API answered `approve` without a flow run, and what `INFRAHUB_SYNC_REQUIRE_APPROVAL` refused.
  Amended by 0052.
- [0038 — Cancelling a finished plan withdraws it, and a cancelled run is never applied](0038-cancelling-a-finished-plan-withdraws-it.md)
  — **amended by 0071** — why `runs cancel` withdraws a plan that has nothing running, and why `apply`, `approve` and
  `resume` refuse a run in phase `cancelled`.
- [0039 — Workers publish the names of their credential variables so validation can check them](0039-workers-publish-the-names-of-their-credential-variables.md)
  — **superseded by 0057** — why each worker writes the names of its credential variables to the product store, which
  workers count as live, and what grows in the `worker_environments` table.
- [0040 — A v2 configuration converts to a package locally, by v2's own rules](0040-a-v2-configuration-converts-locally-by-v2-rules.md)
  — **partly superseded by 0057** — why `configs convert` is a local command, why fixed tables reproduce v2's environment
  variables and authentication methods, and why it never reads a credential value. Its amendment of 2026-12-16
  records that the command reads adapter declarations from the Sync API.
- [0041 — An IP namespace that a uniqueness constraint needs and the file does not map converts to the `default` namespace](0041-an-unmapped-ip-namespace-converts-to-the-default-namespace.md)
  — why `--live-schema` reads the destination schema and maps an unmapped IP namespace to
  `default` as a peer that exists only in the destination.
- [0042 — The v2 gate passes on no creates and no updates, and on reviewed lists for everything else](0042-the-v2-gate-passes-on-no-creates-and-reviewed-lists.md)
  — why the nightly gate pins v2 2.0.1, what makes it pass, and how its lists of records left
  out and deletes are kept.
- [0043 — The Sync service serves the web interface at the root of its address and the Sync API under `/api`](0043-the-web-interface-is-served-at-the-root-and-the-api-under-api.md)
  — **partly superseded by 0049, amended by 0055** — why every Sync API route moved under `/api`, why the web
  interface keeps a person's token for the browser tab, and why the CLI adds `/api` to
  `INFRAHUB_SYNC_API_URL`.
- [0044 — The base install declares no Redis client, and no code imports the Redis store](0044-the-base-install-declares-no-redis-client.md)
  — why the `redis` dependency and the `RedisStore` import were removed, and the refusal a
  configured store gets. Supersedes 0008.
- [0045 — The Kubernetes deployment orders its start with a hashed Job and a bootstrap record](0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md)
  — **amended by 0077** — why the Helm chart runs the bootstrap as a plain Job named after a hash of its inputs, why the
  Sync API and the worker check a bootstrap record when they start instead of waiting in an init
  container, and why an upgrade can start them before the new Job completes.
- [0046 — Saved plan format 5 records an emptied one-peer relationship](0046-saved-plan-format-5-records-an-emptied-one-peer-relationship.md)
  — **amended by 0071** — why an update records an emptied one-peer relationship as a reference with no peer, why every
  plan is saved in format 5, and why apply writes it as `null` in the one Upsert.
- [0047 — A plan leaves out the deletes of nodes that Infrahub creates itself](0047-a-plan-leaves-out-the-deletes-of-nodes-that-infrahub-creates-itself.md)
  — why a plan reads the creator `__system__` from node metadata, for the kinds listed in
  `INFRAHUB_BUILTIN_NODE_KINDS`, to leave out these deletes, and why no file accepts the delete of
  the `default` namespace by name.
- [0048 — The NetBox demo's schema and package ship in the wheel](0048-demo-assets-ship-in-the-wheel.md)
  — why the wheel carries the demo schema and the `from-netbox` package through `force-include`
  instead of a second copy in git or an image-only path, and why `demo prepare` falls back to the
  repository paths in an editable install. Its amendment of 2026-12-16 records the file name
  `sync-configuration.yml` and the path `development/Dockerfile`.
- [0051 — A schedule's cadence is a Prefect schedule, and the worker admits each scheduled start](0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md)
  — **amended by 0077** — why each Sync schedule is a Prefect schedule matched by slug, why the worker writes the run of
  a scheduled start, how one run for each start is guaranteed, and which starts get no flow run.
- [0052 — A scheduled write to a branch that Infrahub Sync creates for the run needs no Sync approval](0052-a-scheduled-write-to-a-branch-that-sync-creates-needs-no-approval.md)
  — **amended by 0071** — why branch review replaces the Sync approval with the merge of a proposed change, why a
  schedule that writes to the default branch is refused while approval is required, and why the
  worker checks the setting too. Amends 0037.
- [0053 — A scheduled start that waits stores its Prefect state and ends its flow run with the `Pause` signal](0053-a-waiting-scheduled-start-ends-its-flow-run-with-the-pause-signal.md)
  — why a start that waits for a running run or for its destination sets `AwaitingRetry` itself
  and raises `Pause`, and why returning the state fails under a process worker.
- [0049 — Sign-in uses local accounts in the product store, and the environment defines the `admin` account](0049-sign-in-uses-local-accounts-and-the-environment-defines-admin.md)
  — **amended by 0066** — why accounts with passwords, API tokens and sessions replace the tokens of the environment,
  why `admin` follows its variables at each start, and why the old variable is removed at once.
- [0050 — A record holds an account identifier, and a deletion empties the account row](0050-a-record-holds-an-account-identifier-and-a-deletion-empties-the-account-row.md)
  — **amended by 0071** — why records hold `acct_` identifiers that one middleware shows as names, and why a deletion
  changes no past record.
- [0054 — A package can be validated before it is registered](0054-a-package-can-be-validated-before-it-is-registered.md)
  — **amended by 0066 and 0072** — why `POST /configs/validate` and `configs check` run the checks of a registered version on a
  package that is not registered, why the route requires an administrator, and why the service
  parses the file.
- [0055 — `GET /api/health` replaces `GET /api/status`](0055-the-health-endpoint-replaces-status.md)
  — why the health answer follows Infrahub's shape, why workers count through a minimum and a
  stale record never fails it, why the database check reads only, and why the worker container
  healthcheck reads a file that the worker's own timer writes.
- [0056 — A write whose worker disappeared resumes automatically when the site allows it](0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md)
  — **amended by 0071** — why the liveness reconciler resumes a write after rule 6 (`crashed`) or rule 8 only when
  `INFRAHUB_SYNC_AUTOMATIC_RESUME` is on, why a `verify` runs first, why a run is not resumed
  after 3 automatic resumes or after one that saved no progress, and how fixed idempotency keys
  submit each step once. Amends 0027.
- [0057 — The Sync API stores credentials and releases them to the worker account](0057-the-sync-api-stores-credentials-and-releases-them-to-the-worker-account.md)
  — **amended by 0071 and 0072** — why a package names a stored credential in each block, how values are encrypted with a key
  that only the Sync API holds, what the two routes of the `worker` account return, which stored
  versions are refused, and the limits of the execution check and of the receipt check.
  Supersedes 0039; partly supersedes 0026 and 0040.
- [0058 — A maintained source adapter is a registered file, built from its own project](0058-a-maintained-adapter-is-a-registered-file.md)
  — **superseded by 0067 and 0069** — the amendment of constitution principle III to version 2.0.0: why a maintained source adapter
  lives in its own project under `adapters/<name>/`, why the Infrahub adapter stays in the Sync
  package, and the migration plan for the adapters that are not moved yet.
- [0059 — The Compose file defaults its internal credentials](0059-the-compose-file-defaults-its-internal-credentials.md)
  — why the six credentials used only between the Compose services have fixed defaults. Partly
  supersedes 0016. Its amendment of 2026-12-16 gives public defaults to the `admin` password and
  API token, the worker token and the encryption key, so a trial starts with no `.env`.
- [0060 — A configuration uses one adapter version, and a move changes it](0060-a-configuration-uses-one-adapter-version.md)
  — **superseded by 0062** — why the adapter version belonged to the configuration and not to a
  configuration version, why Sync records each validation, what a move validated, and why no adapter
  version was chosen for a configuration registered before the change.
- [0061 — Only registered code runs in a run](0061-only-registered-code-runs-in-a-run.md)
  — **partly superseded by 0067, 0068, 0069 and 0070** — why a run loads only the registered adapter version of its configuration and no installed code,
  what the worker verifies before any read and any credential, and why a kept unpacked copy is compared
  with the file before each use. Supersedes 0006 and 0007, and partly supersedes 0005.
- [0062 — An adapter has one active version, with history and activation of kept versions](0062-an-adapter-has-one-active-version-with-history-and-activation.md)
  — **partly superseded by 0067, 0068 and 0069; amended by 0066** — why every configuration of an adapter runs its active version, what an install validates and why it
  warns instead of waiting, why an activation of a kept version needs no build, which files are kept, and
  when a start activates the version of the image. Supersedes 0060.
- [0063 — A worker builds an adapter from its source, and no code of the project runs during the build](0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md)
  — **partly superseded by 0067; amended by 0066** — why the Sync API stores a source and a worker builds it, why the build runs no build backend,
  where the libraries come from, which steps reach the network, and why the token of a
  repository is stored with its address and not as a stored credential.
- [0064 — The Sync API releases the access values of a build to its worker, and `genericrestapi` is part of the Sync package](0064-the-sync-api-releases-the-access-values-of-a-build-to-its-worker.md)
  — the amendment of constitution principles VI and III to version 2.2.0: why the Sync API stores the token of
  an adapter source and the passwords of the package index setting and releases them only to the worker of a
  build job, for the address stored with each, and why `genericrestapi` may be part of the Sync package.
  **Partly superseded by 0065, 0067 and 0069.**
- [0065 — The deployment sets the build network of a worker](0065-the-deployment-sets-the-build-network-of-a-worker.md)
  — **superseded by 0067** — why the deployment configures the build worker’s package indexes, credentials, proxy and trust settings,
  while the Sync API still releases the adapter source token to the worker that claimed the build.
- [0066 — Built-in roles grant the operations of an account](0066-built-in-roles-grant-the-operations-of-an-account.md)
  — **amended by 0071, 0067 and 0068** — why every account views everything that is not a secret value and runs syncs, why four management roles
  are the whole catalog, the operations that stay with administrators, delegation by Account Managers, why the
  upgrade needs no migration, and why a queued write, a resume and a schedule start check that the account is
  still active. Amends 0049, 0054, 0062 and 0063.
- [0067 — Adapters are installed from Git and stored in the product store, with no build worker and no adapter file](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md)
  — **amended by 0073** — the amendment of constitution principle VI, with record 0069 to version 3.0.0: why the Sync API fetches a
  source once and stores it in PostgreSQL, why the token of an adapter source never leaves the Sync API, why
  sync workers read the package index settings, and why a deployment needs network access. Supersedes 0058 and
  0065; partly supersedes 0061, 0063 and 0064; amends 0066.
- [0068 — Only the last installed version is active, and a Sync release migrates the maintained adapters it pins](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md)
  — why the version installed most recently is active, why one name and version keeps one checksum, how the
  list of a release pins each maintained adapter by commit, which adapters a start replaces, and the order of a
  Sync release. Partly supersedes 0061 and 0062; amends 0066.
- [0069 — The Infrahub adapter and the Generic REST adapter leave the Sync package](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)
  — **amended by 0068 and 0073** — the amendment of constitution principle III, with record 0067 to version 3.0.0: why bootstrap installs the
  Infrahub adapter from Git, why verify, apply and resume use the version that the plan recorded, and why
  `genericrestapi` becomes a project of the adapters repository that other adapters depend on. Partly supersedes
  0061, 0062 and 0064. Its amendment of 2026-12-09 records that 0073 replaces its text that names a uv workspace
  member: an install accepts a `directory` source inside the same repository with no build step of its own, and
  refuses an `editable` or `virtual` source, which is what a uv workspace member gets.
- [0070 — Sync workers pre-heat on a PostgreSQL notification, and check their installed directories against a local manifest](0070-sync-workers-pre-heat-on-a-notification-and-check-a-local-manifest.md)
  — why workers install every active version before a run needs it, why a notification replaces a poll, where
  installed directories live, and what the manifest check finds and does not find. Partly supersedes 0061.
- [0071 — Plan approval is removed, and the checksum of the reviewed plan is the approval of a write](0071-plan-approval-is-removed.md)
  — the amendment of constitution principle I to version 4.0.0: why Infrahub Sync keeps no approval record, what
  human approval means for `apply`, `runs resume`, `sync`, schedules and automatic resume, and why a database
  that an earlier build created is created again. Supersedes 0037; amends 0052 and 0056, and the
  approval parts of 0027, 0029, 0033, 0036, 0038, 0046, 0050, 0057 and 0066.
- [0072 — Destination adapters read their schema through a class method](0072-destination-adapters-read-their-schema-through-a-class-method.md)
  — **amended by 0076** — why a destination adapter outside Sync reads its schema with the class method `read_destination_schema`, why
  its declaration states the yes/no field `destination_schema_read`, why that field sets schema validation in the
  Sync API without a schema-read function, why the peer resolver is a Protocol that names no adapter, and why the
  destination check of the configuration page is a worker job for every destination. It amends constitution
  principle VI to version 4.1.0: the Sync API releases the destination credential to the claim of a destination
  check job. Amends 0054 and 0057.
- [0073 — An adapter lock may take another directory of the same repository as a `directory` source](0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md)
  — why an install accepts a `directory` source inside the fetched repository with no build step of its own,
  why every other local source stays refused, how the stored source and its checksum hold each directory, and
  how a worker installs it. Partly amends 0067 and 0069.
- [0074 — A large relationship update is written as a delta](0074-a-large-relationship-update-is-written-as-a-delta.md)
  — why an update whose node's current peers were read writes each cardinality-many relationship
  with `RelationshipRemove` and `RelationshipAdd` instead of the full peer list, and what changes
  for events, permissions and a partial write. Partly amends 0012. **Amended by 0075.**
- [0075 — A planned write is a Create or an Update, sent in groups](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md)
  — why a planned create is sent as `<Kind>Create` and an update as `<Kind>Update`, in groups of aliased
  mutations; how a resume checks each create and the source of a node it finds; which HTTP 429 answers are
  sent again and how long a group can wait; the private SDK calls; and the reading of constitution principle I
  that the product owner confirmed. Its amendment of 2026-12-23 divides a small write tier between the parallel
  requests. Supersedes 0012; amends 0027 and 0074.
- [0076 — An account can have five destination checks that have not ended](0076-an-account-can-have-five-destination-checks-that-have-not-ended.md)
  — why the Sync API answers the next destination check of an account with `429 destination-check-limit`, why the
  limit is on the checks that have not ended and not on how often they start, why it applies to each account and
  not to the whole site, and until when a check counts. Amends 0072.
- [0077 — The Sync API sets up its own deployment when it starts](0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md)
  — why no separate container runs the setup, when a start runs it and what the setup hash covers, how one
  PostgreSQL lock orders the processes, why each call has a time limit and the whole setup has none, why the
  start ends when a service does not answer, why a later version is refused, and why the bootstrap command
  stays as the repair command. Supersedes parts of spec 018; amends 0026, 0028, 0029, 0045 and 0051.

## Related

- [Knowledge](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/knowledge/index.md) — how the system works after these decisions.
- [Guidelines](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/guidelines/index.md) — the rules they imply for new code.
- [Constitution](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/constitution.md) — the principles they serve.
