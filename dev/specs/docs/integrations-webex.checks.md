# Checks: the Webex adapter page

Page: `docs/docs/integrations/webex.mdx`. Every sentence of the rewritten page, numbered in page
order, with code blocks and MDX comments left out. Table cells count as sentences. 137 entries.

## Subject walk

Format: number, subject, verb, verdict. "def" marks a table cell that is a definition with no verb.

| # | Subject | Verb | Verdict |
| --- | --- | --- | --- |
| 1 | the `webex` adapter | reads, loads | ok |
| 2 | each schema mapping entry | names | ok: a property of the entry |
| 3 | (you, imperative) / you | choose / keep | ok |
| 4 | the adapter | can send, add | ok |
| 5 | the Generic REST API adapter / the Webex adapter | is / follows | ok |
| 6 | the adapter | reads | ok |
| 7 | it (the adapter) | never reads | ok |
| 8-10 | table header and rows | def | ok |
| 11 | the declaration / registration | allows / refuses | ok: a declaration states what it allows; registration is the Sync API operation |
| 12 | every data request / it (the adapter) | is / does not change | ok |
| 13 | you | need | ok |
| 14 | the Sync image | does not include | ok |
| 15 | an Adapter Manager or an administrator | installs | ok |
| 16 | the steps and the options | are in | ok; first draft "as Manage adapter versions describes" had a page as actor, rewritten |
| 17 | version 1.1.0 / installing it | depends on / needs | ok: a dependency is a property of the version |
| 18 | the Sync API | refuses | ok |
| 19 | the example / which (reading them) | reads / needs | ok |
| 20 | each other resource / the Webex scope reference | needs / lists | ok: a reference page lists |
| 21 | (you, imperative) | load | ok |
| 22 | the source block / field `token` | names / holds | ok |
| 23 | the worker / the sync configuration | fills / holds | ok |
| 24 | a Credential Manager or an administrator | creates | ok |
| 25 | the command | asks, does not echo | ok: a CLI command prompts |
| 26 | the adapter | uses, never renews | ok |
| 27 | Webex / the sync / the adapter | refuses, answers / stops / does not try | ok |
| 28 | (you, imperative) | store | ok |
| 29 | the next sync / you | uses / register | ok |
| 30 | the other commands and accounts | are in | ok; first draft "Store source credentials describes" had a page as actor, rewritten |
| 31 | the sync | stops | ok; first draft "a credential gives the sync no token" rewritten |
| 32 | the Webex service app method / the adapter / a stored credential | is not available / gets / cannot hold | ok; first draft "the method renews its own token" gave the method the adapter's action, rewritten |
| 33 | the example | reads | ok: the example configuration defines what a sync reads |
| 34 | its source block | names, sets | ok |
| 35 | (heading line) "To run the example" | none | ok |
| 36 | (you) | load | ok |
| 37 | (you) | check | ok |
| 38 | (you) | create | ok |
| 39 | each command | asks | ok |
| 40 | (you) | put, register, create, review, apply | ok |
| 41 | the commands | are in | ok; first draft "as Run a sync describes" rewritten |
| 42 | every setting | is | ok |
| 43-44 | table header, `url` cell | def | ok |
| 45 | `timeout` cell | def | ok |
| 46 | the adapter (in `retries` cell) | sends | ok |
| 47 | `max_retry_delay` cell | def | ok |
| 48 | Webex / the sync | asks / stops | ok |
| 49 | `page_size` cell | def | ok |
| 50 | it (`page_size`) / the adapter | does not limit / reads | ok: a setting limiting is a property |
| 51 | `org_id` cell | def | ok |
| 52 | Webex | uses | ok |
| 53 | `params` cell | def | ok |
| 54 | `resources` cell | def | ok |
| 55 | (you) | see | ok |
| 56 | (you) / the worker | do not write / fills | ok |
| 57 | registration | refuses | ok |
| 58 | table header | def | ok |
| 59 | `response_key` cell | def | ok |
| 60 | `null` | reads | flagged: a value cannot read. Kept: it is the setting value selecting a behavior, the same shape as the code's docstring; reads naturally in a table cell. Candidate for review |
| 61 | `params` cell | def | ok |
| 62 | they (resource parameters) | replace | ok: a property of precedence |
| 63 | `page_size` cell | def | ok |
| 64 | `parent` cell | def | ok |
| 65 | the adapter | reads | ok |
| 66 | `details` cell | def | ok |
| 67 | the fields it returns | replace | ok |
| 68 | the adapter / the plan | reads / contains | ok |
| 69 | each key | must be | ok |
| 70 | the sync | stops | ok |
| 71 | a query parameter value | is | ok |
| 72 | the adapter | sends | ok |
| 73 | `null` | removes | flagged as 60; kept, same reasoning |
| 74 | every `orgId` | must name | ok |
| 75 | (list of the values) | none | ok |
| 76 | (you) | register | ok |
| 77 | the example | maps | ok |
| 78 | each kind / the sync | uses / updates | ok; first draft "a node keeps its identity" rewritten to name what happens |
| 79-82 | example table | def | ok |
| 83 | `locationId` and `workspaceId` / each value | hold / names | ok |
| 84 | the example | sets | ok |
| 85 | the `mapping` of each entry | is | ok |
| 86 | registration | refuses | ok |
| 87 | (you) | put | ok |
| 88 | (you) | see | ok |
| 89 | (you) | use | ok; first draft "Some Webex resources are read for one parent at a time" was a claim about Webex that no source makes, rewritten |
| 90 | the paths / a query parameter | can hold / can take | ok |
| 91 | this block | reads | flagged: a configuration block cannot read. Kept: a configuration that states what is read; matches 33. Candidate for review |
| 92 | (you) | list | ok |
| 93 | the adapter | does not work out, stops | ok |
| 94 | the adapter | skips, logs | ok |
| 95 | the adapter | skips | ok |
| 96 | the adapter / the time a sync takes | reads / grows | ok; first draft "Every sync reads every record" gave a sync the adapter's action, rewritten |
| 97 | a sync | stops | ok |
| 98 | (you) | see | ok |
| 99 | the adapter | reads, sends | ok |
| 100 | the requests / Webex / the adapter | exceed / answers / waits, tries | ok; an earlier version "Webex applies its rate limit to every request" was a claim about Webex with no source, rewritten to the HTTP 429 behavior in `client.py:306-318` |
| 101 | `parent` and `details` | add | flagged: options cannot add. Kept: the sentence states which options increase the request count; alternative "you add the most requests with" is more awkward. Candidate for review |
| 102 | a record | gets | ok |
| 103 | the same record / (you) | gets / map | ok |
| 104 | a plan / an apply | can list / never runs | ok: a plan lists operations; apply is the operation |
| 105 | (you) | see | ok |
| 106 | the option / the adapter | is not available / refuses | ok |
| 107 | table header | def | ok |
| 108 | Webex | refused | ok |
| 109 | (you) | store | ok |
| 110 | the token | lacks | ok |
| 111 | (you) | ask | ok |
| 112 | Webex | refused | ok |
| 113 | the message | names | ok |
| 114 | (you) | check | ok |
| 115 | Webex | answered, asked | ok; first draft "Webex rate-limited the requests longer than the adapter waits" rewritten |
| 116 | (you) | lower, raise | ok |
| 117 | the adapter | tried, waited | ok |
| 118 | (you) | check | ok |
| 119 | the response | does not contain | ok |
| 120 | the adapter | stops | ok |
| 121 | (you) | set | ok |
| 122 | the adapter | sends, follows | ok |
| 123 | (you) | check | ok |
| 124 | two `orgId` values | name | ok |
| 125 | (you) | use | ok |
| 126 | the source block / the credential | names / has | ok |
| 127 | (you) | name | ok |
| 128 | the adapter | received | ok |
| 129 | (you) / registration | remove / refuses | ok |
| 130 | the credential | does not exist, has | ok |
| 131 | (you) | see | ok |
| 132 | messages and logs | contain | ok |
| 133-137 | Related list entries | def | ok |

Result: 137 entries. 8 subjects rewritten in the draft (16, 30, 31, 32, 41, 78, 89, 96, plus
the troubleshooting cell 115). 4 kept and flagged for review (60, 73, 91, 101).

## Verb walk

Non-technical verbs and expressions, with the sentence number and the verdict against the four
questions of voice-and-tone (metaphor carrying meaning; literal misreading; a product term exists;
natural after the fix).

| Verb or expression | # | Verdict |
| --- | --- | --- |
| loads (each record as a node) | 1 | ok: Infrahub Sync's word for reading records into the sync |
| keep (in Infrahub) | 3 | ok: literal, "store and maintain" |
| hold (every field) | 4 | ok: literal |
| follows (the `Link` header) | 5 | ok: HTTP term |
| allows | 11 | ok |
| refuses | 11, 18, 57, 86, 106, 129 | ok: the product's own term (docs and messages use "refuse") |
| need | 13, 17, 19 | ok |
| include | 14 | ok |
| depends on | 17 | ok: package dependency, literal |
| accepts | 17 | ok |
| lists | 20 | ok |
| fills (the setting) | 23, 56 | ok: used by `credentials.mdx` line 151 |
| holds | 22, 23, 32, 83 | ok: literal, "contains" |
| asks (for the token) | 25, 39 | ok: the CLI prompts |
| echo | 25 | ok: terminal term |
| renews | 26 | ok: token term |
| refuses (the token) / answers | 27 | ok: literal HTTP behavior |
| stops | 27, 31, 48, 70, 93, 97, 120 | ok: the run ends with a failure; the docs use "the run stops" |
| try again | 27, 100 | ok |
| store | 28 | ok |
| gets (access tokens) | 32 | ok; replaced "renews its own" which was figurative and wrong about the actor |
| sets | 34, 84 | ok |
| put (in the `configuration`) | 40, 87 | ok |
| limit | 50 | ok |
| keyed by | 54 | ok: data structure term |
| replace | 62, 67 | ok |
| reference (other kinds) | 68 | ok: schema mapping term `reference` |
| joined with | 72 | ok |
| removes | 73 | ok |
| maps | 77 | ok: product term |
| updates ... instead of creating | 78 | ok; replaced "keeps its identity", which was abstract |
| names (its peer) | 83 | ok: literal, the value identifies the peer |
| work out (the order) | 93 | borderline phrasal verb; kept: plain and literal; "derive" is the alternative |
| skips, logs | 94, 95 | ok |
| grows (with the size) | 96 | ok: literal, increases |
| exceed, answers | 100 | ok; replaced "counts against" (an idiom) and then "applies its rate limit" (unsourced) |
| add (the most requests) | 101 | ok: literal, increases the count |
| built from | 102 | ok |
| list / runs | 104 | ok |
| lacks | 110 | ok |
| lower, raise | 116 | ok |
| contain | 132 | ok |

Result: 47 verbs and expressions listed; 3 replaced in the draft ("renews its own", "keeps its
identity", "counts against"); 1 kept and flagged ("work out", 93).

## Naturalness read

Read the page through after the walks. The page opens with a definition, not "use"; "Choose this
adapter" is the second paragraph. Many sentences have "the adapter" as subject; kept, because the
adapter is the actor in each and a varied subject would hide that. Several troubleshooting cells start with an imperative; kept, because each names the
reader's action after the cause.

## Absence questions

- The situation that makes the adapter relevant: paragraph 2 (keeping Webex locations, workspaces
  and devices in Infrahub with the rest of the inventory; combining a second request per record).
- Every `##` opener says what the section is for: checked; "Limits" and "Troubleshooting" open
  directly with their lists, which name the case in bold or in the first column.
- What the reader can decide: whether the adapter reads their resources, what credential to create,
  how to cut the number of requests, and what to do on each failure.
