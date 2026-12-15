# Checks: the Webex adapter page (round 2)

Covers the sentences added or rewritten in this round of `docs/docs/integrations/webex.mdx`. The sentences
kept from the earlier round were re-verified against the adapter code at `origin/main` of
`opsmill/infrahub-sync-adapters` (see the outline, "Facts re-verified").

## Subject walk (33 sentences)

| # | Subject | Verb | Can the subject do it? |
| --- | --- | --- | --- |
| 1 | the page description (implicit reader) | Install, store, map (imperative) | Yes, the reader acts |
| 2 | The tag of a version | is `webex/v<version>` | Yes, a property |
| 3 | Version 1.1.1 | supports Sync `>=3.0.0a1,<4` | Rewrite considered: a version supports a range is a property stated in the declaration; kept |
| 4 | the install | refuses it | Yes, Sync's install refuses |
| 5 | It (version 1.1.1) | depends on the `genericrestapi` adapter project | Yes, a property of the project |
| 6 | The install | reads the `genericrestapi` directory | Yes, Sync reads it (`git_source.py:35-44`) |
| 7 | you | run one install | Yes, the reader acts |
| 8 | The repository | is private today | Yes, a state |
| 9 | an administrator | records it as an adapter source | Yes |
| 10 | Registration | refuses the settings | Yes, Sync refuses |
| 11 | A worker | reads no environment variable | Yes |
| 12 | (you) | state the value of `org_id` | Yes, imperative |
| 13 | the adapter | refuses an `{env: NAME}` reference | Yes (`client.py:108-113`) |
| 14 | Registration | refuses a sync configuration that states any other setting | Yes |
| 15 | The adapter (`read_only` row) | reads the records and marks them | Yes |
| 16 | which (the flag `IGNORE`) | the diffsync library describes ... | Yes, the library's own description |
| 17 | (TODO comment) no page or test | shows | Rewrite considered: a page shows; kept, it is a comment |
| 18 | The worker log | records the number of requests | Yes, the log holds a record |
| 19 | (you) | view it | Yes, imperative |
| 20 | `plan` and `sync` | print | Yes, commands print |
| 21 | The error class | is `WebexHTTPError` | Yes, a property |
| 22 | The adapter's message | is not in that output | Yes, a state |
| 23 | Sync | records the failure type | Yes |
| 24 | `WebexHTTPError` | holds no HTTP response | Yes, a class holds attributes |
| 25 | the message | is in the worker log | Yes |
| 26 | (you) | View it | Yes |
| 27 | Registration | refuses two causes | Yes |
| 28 | you | read them | Yes |
| 29 | The finding `undeclared-setting` | names a setting | Yes, a finding names |
| 30 | The finding `credential-field-missing` or `credential-not-found` | names a credential | Yes |
| 31 | The adapter's messages | contain no token | Yes |
| 32 | the adapter (skip_unresolved_references) | refuses it | Yes |
| 33 | Troubleshooting table cells (13 rows) | checked as one group: each cell has the subject Webex, the token, the response, the adapter, or the reader; each can perform its verb (refused, lacks, answered, tried, does not contain, sends, name, has) | Yes |

Result: 0 sentences rewritten for an actor that cannot act. Rows 3 and 17 were considered and kept.

## Verb walk (27 non-technical verbs and expressions)

| # | Expression | Sentence | Literal? |
| --- | --- | --- | --- |
| 1 | supports (a Sync range) | Version 1.1.1 supports Sync ... | Literal: the declaration lists the range |
| 2 | refuses | the install refuses it | Literal, Sync's own word |
| 3 | depends on | It depends on the genericrestapi adapter project | Literal, a package dependency |
| 4 | reads (a directory) | The install reads the directory | Literal |
| 5 | records (as an adapter source) | an administrator records it | Literal, the product's verb |
| 6 | read (an environment variable) | A worker reads no environment variable | Literal |
| 7 | state (a value) | state the value of `org_id` | Literal |
| 8 | marks (records with a flag) | marks them with the flag | Literal |
| 9 | holds (no HTTP response) | holds no HTTP response | Literal |
| 10 | stops | The adapter stops rather than reading | Literal, kept from the earlier round |
| 11 | skips | the adapter skips a parent | Literal |
| 12 | asked for (a wait) | Webex asked for a wait | Literal |
| 13 | waited longer | waited longer after each attempt | Literal |
| 14 | names (a setting) | The finding names a setting | Literal, kept: a finding states a name |
| 15 | records (the failure type) | Sync records the failure type | Literal |
| 16 | print | plan and sync print | Literal |
| 17 | view (the log) | view it with `runs logs` | Literal, product term |
| 18 | answered (HTTP 429) | Webex answered HTTP 429 | Literal |
| 19 | repeats | the message repeats the Webex message | Literal |
| 20 | removed | with tokens and URLs removed | Literal |
| 21 | compare | Compare the block with Settings | Literal |
| 22 | lower / raise (a number) | Lower the number of requests; raise `retries` | Literal |
| 23 | is listed before | listed before its child in `order` | Literal |
| 24 | map (an identifier) | Map the identifier from a field | Product term |
| 25 | contain | The adapter's messages contain no token | Literal |
| 26 | cut (a release) | The release is cut (TODO comment) | Idiom: replaced with "is made" |
| 27 | registers / registration | Registration refuses | Product term |

Result: 1 expression replaced (item 26, in an HTML comment); 0 on the rendered page.

## Mechanical checks

- `uv run rumdl check`: no issues.
- `vale`: 0 errors, 0 warnings, 0 suggestions.
- Words `simple`, `simply`, `easy`, `easily`, `just`: no matches on the page.
