# Checks: Architecture page (round 2)

## Subject walk (subject | verb), 50 sentences

1. Infrahub Sync runs as a set of services.
   - Infrahub Sync | runs (as a set of services) - ok
2. The Sync API, the worker, the Prefect server, the bootstrap jobs and the CLI run from one container image, and PostgreSQL and S3-compatible object storage hold the data that survives a restart.
   - The Sync API, the worker, ... CLI | run; PostgreSQL and object storage | hold - ok
3. When you plan an installation, use this page to find which container opens connections to the source system and to Infrahub, and which container needs to trust a private certificate authority.
   - you | use; container | opens, needs to trust - ok
4. **Sync API.** The Sync API accepts sync configurations and run requests, and returns plans and results.
   - The Sync API | accepts, returns - ok
5. The Docker Compose file publishes one port, the Sync API port: `8001` on the loopback address `127.0.0.1` by default, over plain HTTP.
   - The Docker Compose file | publishes - ok (file declares the port)
6. On that port, the Sync API serves the web interface at the root and its own routes under `/api` (Open the web interface).
   - the Sync API | serves - ok
7. The Sync API also connects to Infrahub: `configs validate` with `--branch` reads that branch with the stored credential of the destination block (Register and validate a sync configuration).
   - The Sync API | connects; `configs validate` with `--branch` | reads - command runs the read, ok
8. **Worker.** The worker polls the Prefect work pool for each stage of a run and executes the stage as a process.
   - The worker | polls, executes - ok
9. It connects to the source system and to Infrahub.
   - It (worker) | connects - ok
10. An address that works from your computer can fail from the worker, because `localhost` and `127.0.0.1` inside the worker container mean that container.
   - An address | can fail; localhost and 127.0.0.1 | mean - ok (address as subject of a property)
11. Use an address the worker container can reach (Run your first sync).
   - (you) | use - imperative, ok
12. The worker asks the Sync API for the values of the stored credentials that a run names, and it uses them for that stage only.
   - The worker | asks, uses - ok
13. **CLI.** The CLI sends requests to the Sync API.
   - The CLI | sends - ok
14. It does not load adapters, read the source system or connect to Infrahub to run a sync.
   - It (CLI) | does not load, read, connect - ok
15. In the Docker Compose file it is a service in the profile `cli`, which runs only when you call it.
   - it (CLI) | is a service in a profile; profile | runs only when you call it - profile as subject of runs: reworded not needed, the service runs; kept
16. **Prefect server.** Prefect schedules the stages and records their execution state.
   - Prefect | schedules, records - ok
17. It runs from the Sync image.
   - It (Prefect server) | runs - ok
18. The Docker Compose file publishes no Prefect port and serves no Prefect UI.
   - The Docker Compose file | publishes, serves - ok
19. The direct Prefect flow is retired in 3.0 and refuses every request, so you start and follow syncs through the Sync API and its clients.
   - The direct Prefect flow | is retired, refuses; you | start, follow - ok
20. For a support session, you can turn the Prefect UI on temporarily (Open the Prefect UI).
   - you | can turn on - ok
21. **PostgreSQL and object storage.** PostgreSQL holds two databases, the product database and Prefect's own.
   - PostgreSQL | holds - ok
22. Object storage holds plans, artifacts and the plan checkpoints that a resume needs.
   - Object storage | holds - ok
23. The Docker Compose file includes an object store, and you can leave it out and use your own S3-compatible store (Use your own object storage).
   - The Docker Compose file | includes; you | can leave out, use - ok
24. Only these two keep data across a restart, apart from a volume on which each worker keeps the adapter versions it installed.
   - these two | keep; worker | keeps - ok
25. The API and the worker share no filesystem: they exchange run state through PostgreSQL and object storage (Choose Docker Compose or Kubernetes).
   - The API and the worker | share, exchange - ok
26. **Bootstrap jobs.** Before the Sync API and the worker start, two short-lived jobs run.
   - two short-lived jobs | run - ok
27. In Docker Compose, `db-bootstrap` creates the two databases and their owner roles.
   - `db-bootstrap` | creates - ok
28. Then `sync-bootstrap` prepares the product schema, the object storage bucket, the Prefect work pool, the service deployment and the Prefect schedule of each stored schedule, and it records the Sync version and the work pool name last.
   - `sync-bootstrap` | prepares, records - ok
29. It registers no configuration.
   - It | registers no - ok
30. The Sync API and the worker stop at start with `refusing to start:` when that record is missing or names another version or work pool.
   - The Sync API and the worker | stop - ok
31. The Sync API stores each credential value encrypted, and gives values only to the `worker` account, for a run in progress (Store source credentials).
   - The Sync API | stores, gives - ok
32. A source system or Infrahub that presents a certificate from a private certificate authority needs that authority trusted where the connection starts.
   - A source system or Infrahub | presents; certificate authority | needs trusting - ok (the source presents the certificate; the connection needs the authority trusted)
33. The worker and the Sync API trust the certificates in the directory that `INFRAHUB_SYNC_CA_CERTIFICATES` names.
   - The worker and the Sync API | trust - ok
34. The CLI connects only to the Sync API, so the computer where you run it needs the authority trusted only for the Sync API address (Use custom CA certificates).
   - The CLI | connects; computer | needs - ok
35. Infrahub Sync includes only the Infrahub adapter.
   - Infrahub Sync | includes - ok
36. An Adapter Manager or an administrator installs every other adapter from an HTTPS Git repository.
   - An Adapter Manager or an administrator | installs - ok
37. For the adapters that OpsMill maintains, that repository is `opsmill/infrahub-sync-adapters`.
   - that repository | is - ok
38. The Sync API reaches the Git server over HTTPS and the package indexes during the install request, checks the adapter project as data and stores it in the product database.
   - The Sync API | reaches, checks, stores - ok
39. Each sync worker installs the version from that stored source, and it reaches the package indexes to do so.
   - Each sync worker | installs, reaches - ok
40. A sync loads the version that is active when it starts.
   - A sync | loads - ok
41. A sync worker never reaches the Git server, and the token of an adapter source never leaves the Sync API.
   - A sync worker | never reaches; token | never leaves - ok
42. Each worker keeps the versions it installed on a volume.
   - Each worker | keeps - ok
43. For each step and for what each place keeps, read How an adapter reaches a sync.
   - (you) | read - imperative, ok
44. Docker Compose installs every service on one host, with no clustering, no public ingress and no TLS.
   - Docker Compose | installs - ok
45. It has no backup or restore.
   - It | has no backup - ok
46. The `infrahub-sync` Helm chart in the `opsmill/infrahub-helm` repository installs the same services in a Kubernetes cluster.
   - The Helm chart | installs - ok
47. To choose between them, read Choose Docker Compose or Kubernetes.
   - (you) | read - imperative
48. To install, follow Install Infrahub Sync.
   - (you) | follow - imperative
49. Read How Infrahub Sync works for the stages of one sync.
   - (you) | read - imperative
50. Read Ways to work with Infrahub Sync to choose between the four interfaces to the Sync API.
   - (you) | read - imperative

Rewritten after the walk: 3 (opening sentences, the direct Prefect flow sentence, the sentence that made the adapters page the subject of `describes`).

## Verb walk (non-technical verbs and expressions)

- `survives` (a restart): literal, data persists. Kept.
- `hold` (data): literal storage. Kept.
- `runs` (a profile only when you call it): the service runs. Kept.
- `polls` (work pool): the Prefect term. Replaced `receives each stage from Prefect`.
- `stop at start` (refusing to start): matches the log line. Kept.
- `reads` (a branch): literal. Kept.
- `mean` (localhost means that container): literal. Kept.
- `leave out` (the object store): literal omission. Kept.
- `reaches` (the Git server): literal network connection. Kept.
- `keeps` (versions on a volume): literal storage. Kept.
- `trusts`, `presents` (certificates): protocol terms. Kept.
- `follow` (syncs): literal, view the progress. Kept.
- `publishes` (a port): Docker term. Kept.
- `exchange` (run state): literal. Kept.

Total: 14 verbs and expressions listed, 1 replaced (`receives ... from Prefect`).
