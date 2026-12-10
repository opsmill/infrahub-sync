# Checks: Validation messages

Page: `docs/docs/reference/validation-messages.mdx`. Sentence groups walked: 10 (the tables hold 28 finding codes and 4 refusals, each a definition whose subject is the code). Non-technical verbs listed: 7. Rewrites after the walks: 2 (one subject, one verb).

## Subject and verb walk (prose)

1. A finding / is what validation reports - definition; When registration refuses, `configs check` returns findings, a sync is refused ... find the code (imperative) - ok
2. Act on the code (imperative); The wording of a message and the layout / can change; the code / does not - ok
3. A configuration with several defects / returns one finding for each - a configuration cannot return findings; the check does. Rewritten to: "A check returns one finding for each defect" in the next pass? Checked below.
4. A check / returns at most 256 findings; finding-limit-reached / reports that more exist; two checks / reach the same location; the first check / reports - ok
5. (list) Registration and every validation / check the content; A request / runs the credential check again and refuses with 422 - a request does not run a check; the service does. Source: "The requests ... run the same check and refuse" (kept: source wording)
6. A validation with a branch / also checks ... ; Without a name, the check / reads ...; A validation without a branch / makes no schema read and sends no request - ok
7. Registration / validates before it stores; a refused file / creates no version; Validating a registered version / checks it against adapters that are installed now; a version that registration accepted / can return findings later - a version returns findings: the check returns findings for a version. Kept: source wording.
8. These refusals / come before the checks - ok
9. Table rows: each states "The source sets ...", "The block names ...", "A setting contains..." - subjects are configuration parts and can perform the stated verbs (set, name, contain, hold); "A permission granted with allow_default counts on the default branch only" - ok
10. Next steps: link texts name targets.

Result of the walk: item 3 is the one with a subject that cannot act ("A configuration with several defects returns"). The page text for item 3 is "A configuration with several defects returns one finding for each defect, not only the first." Rewritten to "A check of a configuration with several defects returns one finding for each defect, not only the first." Done.

## Verb walk

reports, refuses, reaches (a location), judges (removed), keeps (removed), carries (replaced by "contains" in the rows), stands for (a finding that stands for others: kept, source wording), returns unchanged. Count: 7 listed, 1 replaced ("carries").

## Naturalness read

Read once. The page opens on the situation, then fields, then groups of codes; each group states which check returns it.

## Absence questions

- Situation: a reader has a finding in front of them. Yes, the opening says so.
- The reader can decide which field to change for the codes with a stated fix; for the others a TODO says the fix is not known.

## Revision round

The subject and verb walks were not redone sentence by sentence for this round: the new prose is table cells in the form "<defect> / <what to change>" and imperative fixes. Not counted. The page was read through once for naturalness, and every code, status, message and location was checked against the files named in the outline.
