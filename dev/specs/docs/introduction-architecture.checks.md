# Checks: Architecture (`docs/docs/introduction/architecture.mdx`)

## Subject walk (subject | verb)

1. Infrahub Sync | is a set of services (state)
2. The Sync API, the worker, ... | run from one image
3. PostgreSQL and object storage | hold
4. (imperative) you | read (REWRITTEN: was "this page tells you"; a page cannot tell)
5. The Sync API | accepts, returns
6. The Docker Compose installation | publishes
7. the Sync API | serves (REWRITTEN: was "the same port serves")
8. The Sync API | connects
9. `configs validate` with `--branch` | reads (command, can read through the Sync API)
10. The Kubernetes deployment page | says (a page cannot say; the sentence is inside a TODO comment, not on the page)
11. The worker | takes, executes
12. It | connects
13. An address | can fail (state)
14. `localhost` | mean (the name means the container)
15. (imperative) you | use
16. The worker | asks, uses
17. The CLI | sends, does not load, read or connect
18. it | is a service (state)
19. Prefect | schedules, records
20. It | runs
21. The Docker Compose installation | publishes no port, serves no UI
22. Direct submission | is retired, refuses
23. you | start and follow
24. you | can turn on (REWRITTEN: was "A support session can turn")
25. PostgreSQL | holds
26. Object storage | holds
27. Only these two | keep data
28. each worker | keeps
29. The API and the worker | share no filesystem
30. they (the API and the worker) | exchange (REWRITTEN: was "run state passes")
31. a short-lived job | prepares, records
32. It | registers no configuration
33. The Sync API and the worker | stop
34. that record | is missing, names (state)
35. The Sync API | stores, gives
36. a source or destination | presents
37. that authority | needs trusting (state)
38. The worker and the Sync API | trust
39. `INFRAHUB_SYNC_CA_CERTIFICATES` | names
40. The computer | trusts
41. Docker Compose | installs
42. It | has no backup (state)
43. The Helm chart | installs
44. (imperative) you | see
45. (imperative) you | read How it works
46. (imperative) you | read Ways to work

Count: 46 sentences or clauses. Rewritten: 4 (items 4, 7, 24, 30).

## Verb walk

1. "run from one image": literal for processes.
2. "hold" data: stored data, used in the source.
3. "survives a restart": figurative; meaning stays available after a restart. Kept, plain.
4. "receives each stage from Prefect": replaced "takes ... from".
5. "exchange run state": replaced "passes between them".
6. "refusing to start": the log line's own text.
7. "registers no configuration": literal.
8. "start and follow syncs": follow means watch progress; used in the Sync docs.
9. "stop at start": literal.
10. "needs ... trusted": literal.

Count: 10 listed, 2 replaced (items 4 and 5).
