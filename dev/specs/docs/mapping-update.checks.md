# Checks: mapping/update.mdx (second pass)

## Subject walk

64 prose sentences listed, by section. Code blocks and the three link fragments are not counted.

Opening (1-11): a registered version never changes; you register; a schedule starts; scheduled syncs use; a team changes; the mapping has to match; each plan and each sync reads; a schema change needs; you change; the mapping no longer fits; two triggers lead (replaced "This page covers", a layout reference).
Change the mapping (12-49): the order matters; each one needs; registering needs (role); the Sync API adds no new version (was "no new version is created", actor hidden); Open/drop/Select (imperatives); the review step shows; `configs register` creates; `created` is False; POST needs; the body holds; the answer is; the review step has validated; Register is enabled; the command exits; POST answers 202; the button appears; the status card offers; POST change needs and takes; changing makes you owner; next scheduled syncs run; the Sync API refuses; the answer lists; schedules list and show print; a schedule changes its version only when you change it.
Schema section (50-62): a schema change affects; a plan or sync reads; the Sync API refuses (was "a plan is refused", actor hidden); nothing is written; the hint reads; the refusal applies; a new kind and an optional field leave plans valid; a plan or sync stops; validation reports (was "is reported"); it reports; you change; you create.
Check the result (63-64): every schedule names; every plan was created.

Count: 64 sentences. Rewritten: 4 (the four marked above).

## Verb walk

Non-technical verbs and expressions, each checked against its literal meaning:

1. "leads to" (two triggers lead to a new version) - literal (cause); kept.
2. "affects" (a schema change affects a configuration) - literal; kept.
3. "stops" (a plan stops with an error) - literal, the run ends; kept.
4. "applies" (the refusal applies only to schema the configuration uses) - literal (is in force); kept.
5. "names" (a schedule names a version) - literal, the schedule holds the version; kept.
6. "drop" (drop the file on **Add a version**) - the interface's own word; kept.
7. "leave" (leave saved plans valid) - figurative-ish; kept, meaning unambiguous: the plans stay valid.
8. "fits" (mapping no longer fits the schema) - figurative; kept, the page says what it means (the mapped kind, attribute or relationship is not declared).
9. "reads" (a plan reads the schema) - literal (reads the schema from the destination).

Count: 9 listed, 0 replaced. Earlier round: "follow" and "reaches" were replaced.

## Naturalness read

Read continuously. The four tabbed steps share one shape on purpose (the same task in each interface). No two sections open the same way.
