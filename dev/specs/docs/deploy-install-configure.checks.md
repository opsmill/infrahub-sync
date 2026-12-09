# Checks: Configure Infrahub Sync (`deploy/install/configure.mdx`)

Prose sentences listed: 67 (code, TODO comments and the frontmatter excluded). Subject walk: 67 listed, 7 rewritten. Verb walk: 29 non-technical verbs listed, 4 replaced. Method: I listed each sentence's subject and verb from the final text, then rewrote where the subject could not perform the verb.

## Subject walk

Sentence numbers follow the order of the page.

- 1: "some defaults" / "are suitable" (draft "fit only a trial": rewritten, "fit" was figurative).
- 2: "the passwords" / "are written"; "automatic resume" / "is". ok.
- 3-4: reader / "change"; "PostgreSQL" / "sets"; "a later change" / "needs". ok.
- 5-6: "each setting" / "is named"; "every variable" / "is described" (draft "the optional settings ... describe every variable": a section as actor; rewritten).
- 7-9: "Docker Compose" / "reads"; reader / "set" (draft "Kubernetes reads credentials": the platform does not read; rewritten); "each key" / "is". ok.
- 10-17: "three values" / "have"; "Docker Compose" / "does not start"; "the password", "it", "the key", "the token ... which reads", "it" / is, has, is, is not supported, reads, must differ. ok.
- 18-19: "the tokens and passwords" / "are not"; "an administrator" / "stores". ok (draft "as ... describes": rewritten to "see").
- 20-24: reader imperatives; "the example" / "are". ok.
- 25-26: reader / "change"; "this release" / "has no tested procedure". ok (a property).
- 27-28: "the bundled PostgreSQL" / "runs"; reader / "run". ok.
- 29-31: "the admin account" / "is"; "the installation" / "creates"; reader / "change" (draft "only the environment changes": rewritten); "the CLI and the Sync API" / "refuse"; "the Sync API" / "applies, removes". ok.
- 32-35: reader imperatives; "docker compose restart" / "does not apply"; "the container" / "keeps". ok.
- 36-38: reader imperatives; "the upgrade" / "replaces". ok.
- 39-40: "the Sync API" / "stores, ends"; reader / "change" (draft "Other accounts change through": rewritten; "as ... describes" rewritten).
- 41-45: reader imperatives; "the Prefect string" / "uses". ok.
- 46-49: reader / "point"; "the store" / "must refuse"; "Infrahub Sync" / "relies" (source wording, compose-deployment.mdx lines 530-538); "OpsMill" / "tests, names"; "moving" / "does not copy" (sourced at compose-deployment.mdx lines 546-549). ok.
- 50-55: reader imperatives; "the checks" / "are"; "object content" / "is sent" (draft "crosses the network": rewritten, figurative).
- 56-58: "automatic resume" / "is off"; "the Sync API" / "checks, resumes"; reader / "read". ok.
- 59-62: reader imperatives; "the chart" / "has no value"; "the worker" / "does not read". ok.
- 63-64: reader / "run" (draft "A change to .env needs it": rewritten); "docker compose restart" / "does not read". ok.
- 65-67: reader imperatives; "no pod" / "restarts"; "no bootstrap Job" / "runs". ok.

## Verb walk (non-technical verbs)

fit (replaced by "are suitable"), reads, set, keep, change, stores, creates, handle, run, point, refuse, relies, tests, names, copy, applies, removes, recreate, restart, replaces, ends, checks, resumes, put, send, needs (replaced), crosses (replaced), describes (replaced). "relies" and "refuse" are the product's wording in the sources.

## Naturalness read

Read through once. The tabs repeat a Compose-then-Kubernetes order by design. Sections open with a definition, a rule, a state and an instruction in turn.
