# Checks: Read logs

Page: docs/docs/deploy/observe/logs.mdx. Prose sentences outside tables and code: 26.

## Subject walk (subject -> verb)

1. Infrahub Sync -> keeps (two kinds of log; yes)
2. The log of one sync -> shows (a log shows content; kept)
3. you -> read (reader)
4. The logs of the services -> cover (a set of logs covers services; kept)
5. The container platform -> keeps (yes)
6. Syncs -> run (yes)
7. you -> start (reader)
8. OpsMill support -> asks (yes)
9. Its page -> shows (web interface page; yes)
10. Each line -> shows (a line shows fields; kept, literal)
11. you -> add `--follow` (reader)
12. The answer -> holds (a response holds lines; yes)
13. This log -> needs no access (yes)
14. You -> read, print (reader)
15. Infrahub Sync -> writes (yes)
16. Infrahub Sync -> removes (yes)
17. A value shorter than six characters -> is not removed, appears (yes)
18. you -> check, share (reader)
19. The Sync API -> reads (yes)
20. Prefect -> keeps, deletes (yes)
21. The Compose file -> sets neither (a file sets values; yes)
22. Infrahub Sync -> never deletes (yes)
23. you -> set (reader)
24. `runs logs` -> fails (a command fails; yes)
25. The record, results, files and events -> stay (yes)
26. `GET /events` -> orders (an endpoint orders results; yes)
27. Containers -> share a clock (yes)
28. you -> synchronize (reader)
29. A stage result -> can be listed (passive; actor is the endpoint; kept)

Rewritten: 0 after the first pass; 1 verb replaced in the verb walk.

## Verb walk

1. "Take this format into account": idiom; replaced by "Check this format before you send".
2. "start with the log": literal (begin reading).
3. "keeps" (Prefect keeps a flow run): literal, retains.
4. "stay" (records stay): literal, remain stored.
5. "shows" (a page shows a log): literal.
6. "run" (syncs run): product term.
7. "answers" (a request answers): not used; "The answer holds" is used.

Count: 7 listed, 1 replaced.

## Naturalness read

Read once through. Tabs, a table and a rule differ in shape; no finding.

## Mechanical checks

rumdl 0 issues. Vale 0 errors after the fix in a TODO comment. Word grep for simple/easy/just: 0 matches.
