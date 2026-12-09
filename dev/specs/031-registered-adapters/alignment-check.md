# Alignment check: brief against specification

## Source

The idea brief "Maintained adapters are registered, not built into Sync", as given to `/speckit-specify`
on 2026-11-24. It holds the decisions that the product owner took in the grilling session of the same day:
three journeys, FR-001 to FR-014, the build command, the key entities, seven edge cases, SC-001 to SC-008,
the governance gates, the assumptions and the scope limits. The brief is not a file in the repository. Its
decisions are listed in the section "Clarifications" of [spec.md](./spec.md), under the session of
2026-11-24.

No URL was fetched. The Jira card, the GitHub issue and the pull request named in the brief are its
context, not its requirements.

## Revision of 2026-11-30

The product owner replaced parts of the brief on 2026-11-30, in two sessions recorded in the Clarifications of
spec.md. Where the brief and these decisions differ, the decisions hold, because the product owner took them after
the brief. The changes to the brief:

- A configuration no longer holds an adapter version, and no administrator moves configurations. Each adapter has
  one active version; an install or an activation changes it for every configuration, validates and warns.
  This replaces FR-007 and FR-010 of the brief ("a configuration version records the adapter version", "moves
  those that pass").
- OpsMill no longer signs adapter files, and Sync verifies no signature. This replaces FR-013 of the brief ("short
  names require the signature"). The names of the adapters that the image carries are reserved instead.
- A deployment builds an adapter from a source archive or an adapter source, which the brief left to
  specification 2.
- `genericrestapi` returns to the Sync package, which narrows FR-001 of the brief ("each maintained adapter is its
  own distribution") to nine adapters.

## Verdict

⚠️ MINOR DRIFT (proceeding)

Measured against the brief as the product owner changed it on 2026-11-30, in five sessions. No open question
remains.

## Findings

| Severity | Category | Brief reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Medium | changed by the product owner | FR-007: "a configuration version MUST record the adapter version it was validated with" | FR-022, FR-022a, FR-051 | The record is kept (FR-022a). Each adapter has one active version, and every run loads it (decision A of 2026-11-30). |
| Medium | changed by the product owner | Journey P1 and FR-010: "moves those that pass" | FR-052, FR-053, FR-054 | An install validates the latest configuration version of each configuration and each version that a schedule names, makes the version active whatever the findings, and warns; a run of a version that is not valid is refused (decision A). |
| Medium | changed by the product owner | Journey P1: "the administrator registers the fixed file" | FR-020, FR-047 | The names of the adapters that the image carries are reserved. A fixed maintained adapter is installed from an adapter source of the OpsMill repository at a release tag (third session of 2026-11-30). |
| Low | changed by the product owner | Edge case: "An existing deployment of the alpha releases has configuration versions with no recorded adapter version" | FR-032 | The first start installs and activates the version that the image carries, and validates and warns as an install does (decision E). |
| Low | added | FR-009: "the image holds the files and the bootstrap job registers the missing ones" | FR-032a | A start installs or adds only a file whose checksum the list that the image build wrote names. Asked for by the critique (X2). |
| Low | changed by the product owner | FR-013: "short names such as netbox require the signature" | FR-018 to FR-020 | No signature (decision F). The names of the adapters that the image carries are reserved (answer A of the second session). |
| Low | added | FR-003: the list of declaration fields | FR-007 | The declaration also holds the mapping of credential settings to stored credential fields and two tables of hints, because the Sync package would otherwise still name the adapters (research R2). |
| Low | added | FR-005, edge case "A Sync upgrade changes a shared library" | FR-027, FR-032, FR-034 | The library check runs again at each start and at run start. A start activates the image's version when the active one cannot run. |
| Low | added | FR-014: "MUST NOT select another adapter class through source.adapter" | FR-024a | A configuration version stored before this release that sets it stays readable; its run is refused, and an install lists it as not valid. |
| Low | added | FR-001: "The Infrahub adapter stays in the Sync package" | FR-022b, FR-076 | A source that names `infrahub` or `genericrestapi` records and loads no adapter version. |
| Low | added | FR-010 | FR-055 | An install and an activation can report their warning without changing anything (`--check`). |
| Low | added | FR-008: "MUST load only the recorded adapter version" | FR-026a | A run validates a configuration version that has no recorded validation with the active version, and is refused when the validation has an error finding. |
| Low | added | FR-012: "Each action is written to the audit record" | FR-021 | An install, an activation and a removal carry a reason, as changes to a configuration do today. |
| Low | added | (none) | FR-026b | Creating or changing a schedule validates the configuration version it names. Asked for by the second review (S5). |
| Low | changed | Journey P2 and FR-011: "while a configuration can still run with it" | FR-042, FR-043 | Only the active version cannot be removed; Sync keeps the five most recent files and the active one (decision B). |
| Low | added | FR-010 | FR-056 | Any kept version, earlier or newer, can be made active again with no build. |
| Low | added | FR-001: "webex and msgraphsync have no capability declaration today and get one" | FR-010 | Each also gets a documentation page and an example, which constitution principle III requires of every adapter. |
| Low | added | FR-005 | FR-015, last items | A file that contains something Python would run or import by itself is refused. Asked for by the critique (E12). |
| Low | added | Governance gates: amendment of principle III | FR-049, FR-049a, FR-049b | The amendment of principle III was merged before the first adapter moved out of the package. Principle VI gets a third exception for the access values of builds. |
| Low | changed | SC-004: "100% of runs record adapter name, version and checksum" | SC-004 | Narrowed to runs that read a source through an installed adapter. An `apply`, a `verify` and a run whose source is `infrahub` or `genericrestapi` load no adapter file. |
| Low | added | (none) | SC-009, User Story 6 | The brief states the value for OpsMill ("each adapter has its own version and release") without a journey. The release of one adapter is a release tag, a PyPI package and a GitHub release with the prebuilt adapter file. |
| Low | changed by the product owner | The build command of the brief | FR-045, FR-046, FR-081 | The build command runs the one build code of the worker; it runs no build backend and no load check, and an adapter with compiled code of its own is not supported in 3.0 (fourth session of 2026-11-30). |

Checked and found aligned: the entities; the seven edge cases; SC-001, SC-002, SC-003, SC-005
to SC-008 with their numbers; the governance gates; the assumptions; and every item of "Out of scope", including
that pull request #445 is not the mechanism.

## Action

Proceed. No finding is open.
