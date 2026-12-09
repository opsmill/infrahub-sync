# Checks: Microsoft Graph adapter page (`docs/docs/integrations/msgraph.mdx`)

Method: every prose sentence, list item and table cell of the rewritten page, with code blocks and MDX
comments removed, was extracted by script (167 items, including 26 table rows, 5 related-page entries
and 9 code-only list items). Each item's subject and verb were written out and checked. The table below
lists each item whose first draft failed and the rewrite; the items that passed are listed after it by
their subject, grouped.

## Subject walk

167 items listed. 24 rewrites, in the rows below (two rows are the same sentence, 4).

| # | First draft (subject → verb) | Problem | Rewrite |
| --- | --- | --- | --- |
| 4 | each sync → reads the directory | a sync does not read; the adapter does | "The adapter reads the directory again on each sync, so the plan lists…" |
| 4 (earlier) | users, groups and memberships → follow the changes | figurative, and wrong: deletes are not applied | the plan → lists what changed |
| 6 | a schema mapping entry → reads every user | an entry does not read | "For each schema mapping entry, the adapter reads…" |
| 16 | version 1.0.1 → declares | a version does not act | "The declaration of version 1.0.1 lists the source role only." |
| 17 | registration → refuses | hides the actor | "When you register…, Infrahub Sync refuses it…" |
| 22 | creating it → needs an administrator | gerund subject | "An Entra ID administrator creates it." |
| 30 | a page → describes | a page does not act | "For the install, see…; for the mount, see…" |
| 37 | the sync configuration → maps group members | the reader maps | "when you map group members" |
| 44 | the sync configuration → states identifiers | a file does not state | "You write the two identifiers in the sync configuration" |
| 53 | a page → describes both commands | a page does not act | "Both commands are described in…" |
| 54 | the source block → does not state it | hides the reader | "so you do not write it in the source block" |
| 55 | registration → refuses | hides the actor | "At registration, Infrahub Sync refuses:" |
| 80 | the entry → reads | an entry does not read | "names what the adapter reads for that entry" |
| 86 | `true` → sends the request | a value does not send | "With `true`, the adapter sends…" |
| 87 | the collection → reads the users | a collection does not read | "the adapter reads the users…" |
| 92 | an advanced query → reads an index | a query does not read | "Graph answers an advanced query from an index…" |
| 113 | the sync configuration → sets no `order` | the reader sets it | "When you set no `order` in the sync configuration" |
| 115 | the example configuration → reads | a file does not read | "With the example configuration, the adapter reads…" |
| 117 | this extract → leaves out, shortens | an extract does not act | "In this extract…, the destination block is left out…" |
| 119 | every sync → reads | as 4 | "The adapter reads the full collections on every sync." |
| 120 | member reads → send | a read does not send | "The adapter sends at least one member request per group…" |
| 123 | a collection → can miss changes | a collection does not act; "miss" figurative | "the records may not include changes made shortly before the sync" |
| 149 | the sync → reads members | as 4 | "the adapter reads" |
| 158 | a field → reads a Graph property | a field does not read | "The Graph property of a field… matches more than one loaded node." |

Subjects kept, grouped (each checked; the subject can perform the verb, or the sentence is a definition
or a property):

- the adapter / it (reads, loads, sends, signs in, needs, resolves, leaves out, logs, checks, waits,
  requests, applies, got): 31 items.
- Infrahub Sync (refuses, gives, loads): 4 items.
- Graph / Microsoft Graph (accepts, answers, updates, requires, returns, refuses, rejected, limits,
  asks): 10 items.
- the reader, as "you" or imperative (need, register, add, grant, note, write, store, set, load, check,
  create, copy, replace, plan, apply, map, use, separate, turn, list, move, raise, lower, run): 38 items.
- Administrators and roles (an administrator records; an Adapter Manager or an administrator installs; a
  Credential Manager or an administrator creates; an Entra ID administrator creates): 4 items.
- each sync worker / the worker (installs, loads): 2 items.
- the Sync service (refuses), a run (fails), the sync (stops): 8 items.
- the `azure-identity` library (reads), a proxy (can cause): 2 items.
- Definitions and properties (the adapter is a project; Microsoft Entra ID is the directory; the
  libraries contain compiled code; the `id` does not change; `members` is not a Graph property; a
  collection cannot be named; application permissions have no effect; a page is valid; the message
  starts with, contains, names, lists; the `mapping` of a field names; the example directory holds;
  `AZURE_AUTHORITY_HOST` is the address; error codes mean): 24 items.
- Table cells (noun phrases, no verb, or "the adapter" as subject): 26 items, checked as prose.
- Code-only list items and fragments ("To try it:", "For Graph:", command lines): 9 items, no subject.

## Verb walk

52 non-technical verbs and expressions listed. 7 replaced.

| Verb or expression | Sentence | Verdict |
| --- | --- | --- |
| follow (the changes) | opening, first draft | replaced: figurative, and claimed deletes are applied |
| reaches (a nested property) | mapping rules | replaced: "Separate the names of nested properties with a dot" |
| miss (changes) | limits | replaced: "may not include changes" |
| used up (retries) | timeout | replaced: phrasal verb; "When no retries are left" |
| select further | collections | replaced: "filter the records further" |
| follows (the rules) | mapping rules | replaced: "applies the schema mapping rules" |
| carries (the error code) | HTTP 400 | replaced: "contains" |
| reads, loads, sends, installs, signs in, stores, resolves, logs, waits, requests | throughout | kept: literal |
| relate (nodes relate to people) | opening | kept: Infrahub relationship sense |
| managed (in Entra ID) | opening | kept: literal |
| lists, names, holds, contains, means | throughout | kept: literal |
| refuses, rejected, accepts, answers | throughout | kept: literal (a request or registration is refused) |
| records (a source), creates, grant, note, store, set, expires | install and credential sections | kept: literal |
| selects (`name` selects the adapter) | example block | kept: a configuration key selecting a value |
| leaves out, left out | membership, example | kept: literal "does not include" |
| limits (the request rate) | throttling | kept: literal |
| cause (such responses) | empty page | kept: literal |
| try (the example) | example | kept: literal |
| reduce (the number of groups) | throttling | kept: literal |

## Naturalness read

Read the page through once after the walks. The Related entries each say what is on the other page.
Three sections opened with "The adapter"; the Collections and Map
sections were left as they are, because each opening states a different fact.

## Mechanical checks

See the gate summaries in the outline (Step 6, Step 9, Step 11) for the build, rumdl, Vale and word
checks.
