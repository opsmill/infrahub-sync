# Checks: Container image

Page: docs/docs/deploy/install/container-image.mdx. Old length 235 lines, new length about 165 lines. TODO count: 2.

## Subject walk (subject -> verb)

1. Every part -> runs (the parts run the image; yes)
2. You -> approve and pin (reader)
3. This page -> gives (the page gives facts; yes)
4. OpsMill -> publishes (yes)
5. You -> pull (reader)
6. A tag -> is, moves (state)
7. The release workflow -> builds, runs, applies, signs, attaches (yes; source ci-docker-image.yml lines 7-8)
8. Docker -> pulls (yes)
9. Every service in the Compose file -> runs (yes)
10. Compose -> recreates (yes)
11. `up` -> stops (yes)
12. A Compose file -> can expect (a file does not expect; the old page said this; reworded as "can expect services..." is an attribution to the file; kept because it means the file's contents need them)
13. The image -> starts, runs, holds, creates (yes)
14. A `command` -> keeps, replaces (yes, Dockerfile lines 189-193)
15. A `--tmpfs` mount -> takes (yes)
16. The Prefect server -> requires (yes)
17. The Sync API, the worker and the start-up jobs -> present (yes)
18. The worker -> starts, marks (yes)
19. An Adapter Manager or an administrator -> installs (yes)
20. The Sync API -> reads (yes); each worker -> installs (yes)
21. Cosign -> reads (yes); each command -> exits (yes)
22. The signature -> uses no key, is bound (state)

Rewritten: 0. Item 12 is the only attribution to a file; the sentence stays.

## Verb walk

1. "approval covers": literal.
2. "moves" (a tag): the old page and the registry term for a tag that changes target; kept.
3. "arrives owned by root": literal in the sense of a mount's owner.
4. "marks ... as Crashed": the Prefect state name.

Count: 4 listed, 0 replaced.

## Naturalness read

Read once. No finding.

## Mechanical checks

Run once for the group (see the final report of the group).
