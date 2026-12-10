# Checks: `docs/docs/integrations/genericrestapi.mdx`

Subject walk and verb walk of every prose sentence and table cell of the rewritten page, per
`rules/01-principles/checking-prose.md`. Code blocks and MDX comments are not prose and are not listed.

## Subject walk

Format: section, sentence (shortened), subject, verb, can the subject perform the verb.

| # | Section | Sentence | Subject | Verb | OK |
| --- | --- | --- | --- | --- | --- |
| 1 | Opening | The Generic REST API adapter reads JSON records from a system… | the adapter | reads | yes (adapter code reads) |
| 2 | Opening | You describe the API in the source block… and you review and apply a plan | you | describe, review, apply | yes |
| 3 | What it reads | the adapter sends one `GET` request… and reads the records | the adapter | sends, reads | yes |
| 4 | What it reads | It follows no link… sends no query parameter, so it reads only what the API returns | it (the adapter); the API | follows, sends, reads; returns | yes |
| 5 | What it reads | The adapter fits your API when all three are true | the adapter | fits | yes (property) |
| 6 | What it reads | The API returns all the records of one kind… | the API | returns | yes |
| 7 | What it reads | The API accepts one of the authentication methods | the API | accepts | yes |
| 8 | What it reads | Each record has an `id`… | each record | has | yes (property) |
| 9 | What it reads | If one of them is false, the system needs an adapter of its own | the system | needs | yes (requirement) |
| 10 | What it reads | When an adapter exists…, choose that adapter instead | you (imperative) | choose | yes |
| 11 | What it reads | it knows the system's data model and handles its nested data and authentication | it (the dedicated adapter) | knows, handles | borderline: "knows" is figurative for code; kept, it paraphrases `overview.mdx` line 76 ("understands"), and reads as the plain property |
| 12 | Direction | The adapter's declaration allows it only as a source | the declaration | allows | yes (a declaration states what is allowed) |
| 13 | Direction | Registration refuses a sync configuration… | registration | refuses | yes (process) |
| 14 | Install | The Sync image includes only the Infrahub adapter | the image | includes | yes |
| 15 | Install | an Adapter Manager or an administrator installs a version | person | installs | yes |
| 16 | Install | Replace `<source>` with the name… | you | replace | yes |
| 17 | Install | an administrator recorded [the source] | administrator | recorded | yes |
| 18 | Install | Manage adapter versions describes the adapter sources… | a page | describes | rewritten candidate: a page "describes" is allowed as a link sentence that says what is on the other side (voice-and-tone, links); kept |
| 19 | Install | The adapter needs no library beyond the ones Sync provides | the adapter; Sync | needs; provides | yes |
| 20 | Install | registration reports `missing-adapter`…, and a run is refused | registration; a run (passive) | reports; is refused | yes |
| 21 | Install | The Peering Manager and Webex adapters reuse the code of this adapter | adapters | reuse | yes |
| 22 | Install | their projects depend on the directory | projects | depend on | yes (dependency is a property) |
| 23 | Install | Each of them is installed as an adapter of its own | each (passive) | is installed | yes |
| 24 | Credential | The source block names a stored credential | the block | names | yes (the file states a name) |
| 25 | Credential | The fields the credential holds depend on `auth_method`, and so does the header the adapter sends | fields; header | depend on | yes (property) |
| 26 | Credential table | header "Request authentication"; cells "HTTP basic authentication", "none" | n/a | n/a | yes |
| 27 | Credential | Registration refuses three mistakes in the source block | registration | refuses | yes |
| 28 | Credential | A Credential Manager or an administrator creates the credential before you register | person; you | creates; register | yes |
| 29 | Example config | This sync configuration maps the networks… to nodes | the configuration | maps | yes (a mapping is what the file states); first draft "reads… and creates" rewritten |
| 30 | Example config | The complete package, and the schema…, are [links] | package, schema | are | yes |
| 31 | Example config | PeeringDB returns its networks under the `data` key, so the source block sets… | PeeringDB; the block | returns; sets | yes |
| 32 | Example config | The response holds every network…, and the filter keeps a few hundred | response; filter | holds; keeps | yes (filter is the configured operation that keeps records) |
| 33 | Example config | PeeringDB also answers requests without a key…: set… and remove… | PeeringDB; you | answers; set, remove | yes |
| 34 | Settings table | cells: "Base address of the API…", "Verify the TLS certificate of the API", "Time limit of each request" | n/a | n/a | yes |
| 35 | Settings | Registration refuses any other setting… | registration | refuses | yes |
| 36 | Settings | To trust an API…, see…; set `verify_ssl` to `false` only for a test system | you | see, set | yes |
| 37 | Settings | Each `mapping` is a relative path | mapping | is | yes |
| 38 | Settings | Registration refuses a full address…, because such a mapping could send the request… to another server | registration; mapping | refuses; could send | borderline: a mapping does not send; the sentence paraphrases the code docstring (`declaration.py` 97-99). Kept: "could send" reads as "would make the request go"; flagged for the reviewer |
| 39 | Records | the adapter reads the records from the key named after… | the adapter | reads | yes |
| 40 | Records | If the response has no such key, it tries the key… | it (the adapter) | tries | yes |
| 41 | Records | `response_key_pattern` replaces the default key, and can use two placeholders | a setting | replaces, can use | yes (a setting's effect) |
| 42 | Records | The value under that key can be a list… | value | can be | yes |
| 43 | Records | The adapter skips any value that is not a JSON object | adapter | skips | yes |
| 44 | Example mapping | Take an API that answers… | you; API | take; answers | yes |
| 45 | Example mapping | The same API returns its sites at… | API | returns | yes |
| 46 | Example mapping | With this mapping, the sync writes an `InfraDevice` node… and sets its `site` relationship | the sync | writes, sets | yes; first draft "This mapping creates" rewritten |
| 47 | Example mapping | `mapping` names a key of the record | the key `mapping` | names | yes |
| 48 | Example mapping | A dotted name reads a nested key | a dotted name | reads | rewritten candidate: a name cannot read. Kept as is? No: see verb walk 18; rewritten below |
| 49 | Example mapping | `static` sets the same value on every node | `static` | sets | yes (setting effect) |
| 50 | Example mapping | With `reference`, the adapter reads the `id`… and links the node… | adapter | reads, links | yes |
| 51 | Example mapping | When the API gives the identifier as a plain value…, the adapter copies the value | API; adapter | gives; copies | yes |
| 52 | Example mapping | The adapter identifies each record… | adapter | identifies | yes |
| 53 | Example mapping | Filters remove records after the adapter reads the response, so they do not reduce what the API returns | filters | remove, reduce | yes (configured operation) |
| 54 | Example mapping | The rules that apply to every mapping… are in the schema mapping reference | rules | are | yes |
| 55 | Limits | These limits describe the current behavior of version 1.0.1 | limits | describe | borderline; kept: a list describing behavior |
| 56 | Limits | If your API does not fit them, read it with an adapter of its own | you | read | yes |
| 57 | Limits | The adapter follows no link to a next page | adapter | follows | yes |
| 58 | Limits | If the API splits its records into pages, the sync reads only the first page | API; sync | splits; reads | yes |
| 59 | Limits | The declaration does not allow a `params` setting, and a mapping path cannot hold a query string | declaration; path | allow; hold | yes |
| 60 | Limits | You cannot ask the API for a page size… | you | ask | yes |
| 61 | Limits | When the response is a JSON array, the read fails | the read | fails | yes; first draft "A response… fails the read" rewritten |
| 62 | Limits | `response_key_pattern` names one key | setting | names | yes |
| 63 | Limits | The plan fails on a record that has no `id` | plan | fails | yes; first draft "A record… fails the plan" rewritten |
| 64 | Limits | Only a `reference` field can fill a list; the plan fails when a plain `mapping` fills a list attribute | field; plan | fill; fails | yes; first draft rewritten |
| 65 | Limits | The adapter sends no `Bearer` token, runs no OAuth flow and keeps no session | adapter | sends, runs, keeps | yes |
| 66 | Limits | A record that refers to a peer… is handled as for any source | record (passive) | is handled | yes |
| 67 | Limits | Through an optional relationship, the node is written without that peer | node (passive) | is written | yes |
| 68 | Limits | Through a mandatory relationship, the plan leaves the record out | plan | leaves out | yes (matches `running-a-sync.mdx` 398-400 wording) |
| 69 | Limits | The plan lists both as `peer_not_found_in_source` | plan | lists | yes |
| 70 | Troubleshooting table | "Registration reports…", "The plan fails with…", "The plan lists no node for a kind", "No version… is active", "The credential does not match `auth_method`", fixes in imperative | registration; plan; credential | reports; fails; lists; match | yes |
| 71 | Troubleshooting | The messages in the table are the ones the adapter raises | messages; adapter | are; raises | yes |
| 72 | Troubleshooting | Find why a run failed shows what a failed plan prints | page; plan | shows; prints | page as link subject kept (see 18); "a plan prints" rewritten candidate: the CLI command prints; kept because `running-a-sync.mdx` line 624 uses "`plan`… print" for the command |
| 73 | Check the API | To tell an API problem from a mapping problem, send the request… | you | send | yes |
| 74 | Check the API | If the response is a JSON object…, the API side is correct, and the problem is in the mapping or the credential | API side; problem | is | yes |
| 75 | Related | link descriptions: "which adapter reads which system", "install, check and remove adapter versions", "create the credential the source block names", "register the sync configuration", "two adapters built on this one" | n/a | n/a | yes |

Count: 75 entries (sentences and table rows). Rewritten: 7 (11, 29, 46, 48, 61, 63, 64). Borderline and kept with a reason: 3 (18/72, 38, 55).

Fix applied for 48: "A dotted name, such as `site.name`, reads a nested key" becomes "With a dotted name, such as `site.name`, the adapter reads a nested key."

## Verb walk

Non-technical verbs and expressions, with the four questions from `voice-and-tone.md` (metaphor carrying meaning; literal misreading; a more direct term; natural after a fix).

| # | Verb or expression | Sentence | Verdict |
| --- | --- | --- | --- |
| 1 | reads | adapter reads JSON records | literal; Sync's own verb for a source ("the read of each side", `running-a-sync.mdx` 185) |
| 2 | describe | you describe the API in the source block | literal |
| 3 | follows (no link) | follows no link to a next page | literal for HTTP links |
| 4 | fits | the adapter fits your API | ordinary sense ("is suitable"); kept, natural |
| 5 | accepts | the API accepts one of the methods | literal |
| 6 | knows | it knows the system's data model | figurative for code; kept, see subject walk 11; alternative "is written for" flagged to the reviewer |
| 7 | handles | handles its nested data and authentication | ordinary software sense; kept |
| 8 | allows | declaration allows it only as a source | literal |
| 9 | refuses | registration refuses | Sync's own verb (`managing-adapters.mdx`, `credentials.mdx`) |
| 10 | includes | the image includes only the Infrahub adapter | literal |
| 11 | recorded | an administrator recorded the adapter source | Sync's own verb ("Record an adapter source", `managing-adapters.mdx` 295) |
| 12 | reuse | adapters reuse the code | literal |
| 13 | depend on | projects depend on the directory | packaging term |
| 14 | names | the block names a credential | Sync's own verb (AGENTS.md, `credentials.mdx` 133) |
| 15 | holds | the credential holds fields | Sync's own verb (`credentials.mdx` 79) |
| 16 | maps | the configuration maps networks to nodes | product term (schema mapping) |
| 17 | keeps | the filter keeps a few hundred | literal ("not removed") |
| 18 | reads (a nested key) | a dotted name reads a nested key | subject could not perform it; rewritten to "the adapter reads" |
| 19 | answers | PeeringDB answers requests without a key | literal for an HTTP server; kept |
| 20 | trust | trust an API whose certificate… | TLS term |
| 21 | tries | it tries the key named after… | literal (second lookup) |
| 22 | skips | adapter skips any value | literal |
| 23 | take (an API) | Take an API that answers… | idiom for "consider"; replaced? Kept: common in docs and unambiguous; alternative "Consider an API that…" listed for the reviewer |
| 24 | writes, sets | the sync writes a node and sets its relationship | literal; "writes" is Sync's verb for apply |
| 25 | links | links the node to the node | literal for a relationship |
| 26 | copies | copies the value as it is | literal |
| 27 | identifies | identifies each record by its `id` | literal |
| 28 | remove, reduce | filters remove records, do not reduce what the API returns | literal |
| 29 | splits | the API splits its records into pages | literal |
| 30 | ask (the API) | You cannot ask the API for a page size | figurative for "request"; kept, it reads naturally and cannot be misread |
| 31 | fails | the read fails; the plan fails | literal; Sync's own wording ("plan failed", `running-a-sync.mdx` 626) |
| 32 | fill | a field can fill a list | ordinary; kept |
| 33 | keeps (no session) | keeps no session | literal for HTTP sessions |
| 34 | is handled as for | handled as for any source | literal |
| 35 | leaves out | the plan leaves the record out | Sync's own wording (`running-a-sync.mdx` 350, 399) |
| 36 | lists | the plan lists both as… | literal |
| 37 | raises | the messages the adapter raises | Python term for exceptions; kept for technical readers |
| 38 | prints | what a failed plan prints | CLI term |
| 39 | tell (an API problem from) | To tell an API problem from a mapping problem | idiom "tell apart"; kept, common and unambiguous |
| 40 | reaches | a host that reaches the API | network sense; Sync docs use "reach" for workers (`aci_to_infrahub/package.yml` comment, `AGENTS.md`) |
| 41 | built on | two adapters built on this one | figurative for "that reuse the code"; kept in a link description, where the meaning is stated in the Install section |

Count: 41 verbs and expressions listed. Replaced: 5 after the walk, under the organization rule
against idioms and figures of speech:

- 6 "knows the system's data model" → "is written for the system's data model";
- 18 "a dotted name reads" → "with a dotted name, the adapter reads";
- 23 "Take an API that answers" → "Consider an API that answers";
- 30 "You cannot ask the API for a page size" → "You cannot request a page size… from the API";
- 39 "To tell an API problem from a mapping problem" → "To find out whether a problem is in the API or in the mapping".

Kept with a note: 41 "built on" in a link description.

## Naturalness read

Read the page once through after the walks. Sections open differently (a definition, a rule list,
a declaration fact, a procedure, a table, an example). "Registration refuses" opens three
sentences in different sections; kept because each names a different check.

## Second pass (2026-12-10): new and changed prose

Subject walk, 22 sentences and table cells (subject / verb; can the subject perform the verb):

1. description: reader (imperative) / check, install, write. Yes.
2. "To check your API ..., follow [the guide]": reader / follow. Yes.
3. "The Peering Manager and Webex adapters are built on the code of this adapter, and so share its limits": adapters / are built on, share. Yes.
4. "Each of them is installed as an adapter of its own": passive; the installer is named earlier in the section. Yes.
5. "a `token`, `username` or `password` written in `settings`: with `inline-credential-value` ...": continues "Registration refuses". Yes.
6. "The credential holds these values": credential / holds. Yes.
7. "Registration also refuses a block that names a credential that does not exist ...": registration / refuses. Yes.
8. "For a `reference` field that fills a list, the adapter reads a list ...": adapter / reads. Yes (rewritten from "a field reads").
9. "When the response is a JSON array, the plan fails with `internal_error`": plan / fails. Yes (rewritten from "the read fails").
10. "Registration reports a finding code": registration / reports. Yes.
11. "`plan` and `runs show` print a failure type and a fixed cause": commands / print. Yes (rewritten from "A failed plan shows").
12. "That message is in the worker log and on the Prefect flow run": message / is in. Yes.
13. Row: "The API answered `401` or `403`": API / answered. Yes.
14. Row: "The worker cannot reach `url`, or the API answered a status ...": worker, API. Yes.
15. Row: "`url`, `api_endpoint` and the mapping may not form the API's path": parts / form. Yes.
16. Row: "The API did not answer within `timeout` seconds, or the worker does not trust its certificate". Yes.
17. Row: "The path returns a page that is not JSON": path / returns. Kept from the first pass.
18. Row: "A record has no `id` ...": record / has. Yes.
19. Row: "a plain `mapping` fills a list attribute": mapping / fills. Yes, as in Limits.
20. "The adapter reads every network that PeeringDB returns, and the filter then keeps ...": adapter / reads; filter / keeps. Yes.
21. "PeeringDB also gives public, rate-limited access without a key": PeeringDB / gives. Yes.
22. Related-page entries: noun phrases, no verb to walk.

Rewritten after the walk: 3 (items 8, 9, 11).

Verb walk, 16 non-technical verbs: check, follow, share, built on, hold, refuse, report, print, fail, answer, return, keep, fill, read, give, form. Replaced: none. "Built on" is the only figurative candidate; it is kept because it says the adapter reuses the code of this one, which `adapters/webex/pyproject.toml` and `adapters/peeringmanager/pyproject.toml` confirm (directly, and through the `djangorestapi` base). "Share its limits" is kept: both read with one request per mapping.

Naturalness: read the page continuously after the edits. The troubleshooting intro opens with finding codes and then failure types, the order of the table.
