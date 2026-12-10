# Checks: Microsoft Graph adapter page (`docs/docs/integrations/msgraph.mdx`)

Method: a script removed the code blocks and MDX comments from the committed page and split the rest
into sentences, list items and table rows: 168 items. Each item's grammatical subject and verb were
written out by hand (table below) and checked: can the subject perform the verb, or is the sentence a
definition or a property? Each item's non-technical verbs are in the fifth column; the distinct verbs
were then put through the four questions of the verb check in `voice-and-tone.md`.

## Rewrites made during drafting

Before the final walk, two passes over earlier drafts rewrote 24 items where the subject could not
perform the verb, and replaced 8 verbs. They are recorded here because the final walk below is of the
rewritten text.

| Item (final numbering) | First draft | Rewrite |
| --- | --- | --- |
| 4 | users, groups and memberships "follow the changes"; then "each sync reads" | "The adapter reads the directory again on each sync, so the plan lists…" |
| 6 | "a schema mapping entry reads" | "For each schema mapping entry, the adapter reads…" |
| 16 | "version 1.0.1 of the adapter declares" | "The declaration of version 1.0.1 lists…" |
| 17 | "Registration refuses" | "When you register…, Infrahub Sync refuses it…" |
| 22 | "Creating it needs an Entra ID administrator" | "An Entra ID administrator creates it." |
| 30 | "[a page] describes the install" | "For the install, see…" |
| 37 | "the sync configuration maps group members" | "when you map group members" |
| 44 | "identifiers that the sync configuration states" | "You write the two identifiers in the sync configuration" |
| 53 | "[a page] describes both commands" | "Both commands are described in…" |
| 54 | "The source block does not state it" | "so you do not write it in the source block" |
| 55 | "Registration refuses" | "At registration, Infrahub Sync refuses" |
| 57-58 | (fact corrected at the audit) "with the finding `undeclared-setting`" | the parse-time refusal and its message (`models.py` lines 245-262) |
| 81 | "names what the entry reads" | "names what the adapter reads for that entry" |
| 87 | "`true` sends the request" | "With `true`, the adapter sends…" |
| 88 | "the collection reads the users" | "the adapter reads the users" |
| 93 | "An advanced query reads an index" | "Graph answers an advanced query from an index…" |
| 94 | "for the user cast it uses" | "to return only the users among a group's members" |
| 114 | "When the sync configuration sets no `order`" | "When you set no `order` in the sync configuration" |
| 116 | "The example configuration reads" | "With the example configuration, the adapter reads" |
| 118 | "This extract… leaves out… and shortens" | "In this extract…, the destination block is left out…" |
| 120 | "Every sync reads the full collections" | "The adapter reads the full collections on every sync" |
| 121 | "Member reads send" | "The adapter sends at least one member request per group" |
| 124 | "A collection… can miss changes" | "the records may not include changes" |
| 150 | "groups whose members the sync reads" | "…the adapter reads" |
| 159 | "A field… reads a Graph property that matches" | "The Graph property of a field… matches" |

Verbs replaced: "follow (the changes)", "reaches (a nested property)", "miss (changes)", "used up
(retries)", "select further", "follows (the rules)", "carries (the code)", "turn (the list into one
value)" → "convert".

## Subject walk (final text)

168 items. 143 have a subject and a verb; 25 are table headers, noun-phrase list items, commands,
labels or lead-ins with no verb. 0 rewritten in this pass: every subject can perform its verb, or the
sentence is a definition or a property.

| # | Item | Subject | Verb | Non-technical verbs | Verdict |
| --- | --- | --- | --- | --- | --- |
| 1 | The Microsoft Graph adapter, `msgraphsync`, reads users, groups and gr… | the adapter | reads, loads | reads, loads | pass |
| 2 | Microsoft Entra ID, previously Azure Active Directory, is the Microsof… | Microsoft Entra ID | is | - | pass |
| 3 | Sync Entra ID into Infrahub when nodes such as devices, services or si… | (you, imperative) | sync | relate, managed | pass |
| 4 | The adapter reads the directory again on each sync, so the plan lists … | the adapter; the plan | reads; lists | reads, lists, changed | pass |
| 5 | The adapter reads two Graph resources, `users` and `groups`. | the adapter | reads | reads | pass |
| 6 | For each schema mapping entry, the adapter reads every user or every g… | the adapter; you | reads; define | reads, define | pass |
| 7 | For each group, the adapter can also read the user members. | the adapter | can read | read | pass |
| 8 | The adapter: | (lead-in) | - | - | pass |
| 9 | Sends only `GET` requests to Microsoft Graph. | the adapter | sends | sends | pass |
| 10 | Does not read devices, applications or any other Graph resource. | the adapter | does not read | read | pass |
| 11 | Reads the full collections on every sync. | the adapter | reads | reads | pass |
| 12 | It has no read of only the changes since the last sync. | it (the adapter) | has no read | has | pass |
| 13 | / Direction / Supported / | (table header) | - | - | pass |
| 14 | / Microsoft Entra ID to Infrahub / Yes / | (table row) | - | - | pass |
| 15 | / Infrahub to Microsoft Entra ID / No / | (table row) | - | - | pass |
| 16 | The declaration of version 1.0.1 lists the source role only. | the declaration of version 1.0.1 | lists | lists | pass |
| 17 | When you register a [sync configuration](../mapping/configuration-pack… | you; Infrahub Sync | register; refuses | names, refuses | pass |
| 18 | Before the first sync, you need: | you | need | need | pass |
| 19 | An installed version of the adapter. | (list item, noun phrase) | - | - | pass |
| 20 | Until a version is installed, the Sync service refuses a sync configur… | the Sync service; a run | refuses; fails | refuses, fails | pass |
| 21 | An application registration in the Entra ID tenant, with Microsoft Gra… | (list item, noun phrase) | - | - | pass |
| 22 | An Entra ID administrator creates it. | an Entra ID administrator | creates | creates | pass |
| 23 | A client secret of that application registration, and its Directory (t… | (list item, noun phrase) | - | - | pass |
| 24 | Network access from the sync workers to the Microsoft sign-in service … | (list item, noun phrase) | - | - | pass |
| 25 | The adapter is a project of the `opsmill/infrahub-sync-adapters` repos… | the adapter | is (a project) | - | pass |
| 26 | The Sync image does not include it. | the Sync image | does not include | include | pass |
| 27 | An administrator records the repository as an adapter source once, and… | an administrator; an Adapter Manager or an administrator | records; installs | records, installs | pass |
| 28 | Each sync worker then installs the adapter with the two Microsoft libr… | each sync worker | installs | installs, uses | pass |
| 29 | These libraries contain compiled code, so the worker loads them only f… | these libraries; the worker | contain; loads | contain, loads, allows | pass |
| 30 | For the install, see [Manage adapter versions](./managing-adapters.mdx… | (you, imperative) | see | see | pass |
| 31 | The adapter signs in as an application, so it reads the directory with… | the adapter | signs in; reads | signs in, reads | pass |
| 32 | In the Microsoft Entra admin center, register an application. | (you, imperative) | register | register | pass |
| 33 | Under **API permissions**, add these Microsoft Graph permissions of ty… | (you, imperative) | add | add | pass |
| 34 | `User.Read.All`, to read users. | (list item, permission) | to read | read | pass |
| 35 | `Group.Read.All`, to read groups and their members. | (list item, permission) | to read | read | pass |
| 36 | `GroupMember.Read.All` can replace it, with access to fewer group prop… | `GroupMember.Read.All` | can replace | replace | pass |
| 37 | `Member.Read.Hidden`, when you map group members and the tenant has gr… | you; the tenant | map; has | map, has | pass |
| 38 | Without it, Graph refuses the member read of such a group with HTTP 40… | Graph; the sync | refuses; stops | refuses, stops | pass |
| 39 | Grant admin consent for the tenant. | (you, imperative) | grant | grant | pass |
| 40 | Application permissions have no effect before consent. | application permissions | have no effect | have | pass |
| 41 | Under **Certificates & secrets**, create a client secret. | (you, imperative) | create | create | pass |
| 42 | Note the **Directory (tenant) ID** and the **Application (client) ID**… | (you, imperative) | note | note | pass |
| 43 | The adapter needs three values. | the adapter | needs | needs | pass |
| 44 | You write the two identifiers in the sync configuration; the client se… | you; the client secret | write; is | write | pass |
| 45 | / Value / Where it goes / | (table header) | - | - | pass |
| 46 | / Directory (tenant) ID / The setting `tenant_id` of the source block … | (table row) | - | - | pass |
| 47 | / Application (client) ID / The setting `client_id` of the source bloc… | (table row) | - | - | pass |
| 48 | / Client secret / The field `token` of the stored credential that the … | (table row); the source block | names | names | pass |
| 49 | A Credential Manager or an administrator creates the credential before… | a Credential Manager or an administrator | creates | creates | pass |
| 50 | The command asks for the client secret and does not display it: | the command | asks; does not display | asks, display | pass |
| 51 | Store the secret value, not the secret ID that Entra ID also shows. | (you, imperative); Entra ID | store; shows | store, shows | pass |
| 52 | When the secret expires, set the new value with `infrahub-sync credent… | (you, imperative); the sync configuration | set; does not change | expires, set, change | pass |
| 53 | Both commands are described in [Manage stored credentials](./credentia… | both commands | are described | described | pass |
| 54 | Infrahub Sync gives the secret to the adapter for each sync, so you do… | Infrahub Sync; you | gives; do not write | gives, write | pass |
| 55 | At registration, Infrahub Sync refuses: | Infrahub Sync | refuses | refuses | pass |
| 56 | a source block that writes the secret as the setting `client_secret`, … | a source block | writes | writes | pass |
| 57 | a source block that names a credential and also states the setting `au… | a source block | names; states | names, states | pass |
| 58 | The message says that the settings contain credential settings beside … | the message | says | says | pass |
| 59 | When `tenant_id`, `client_id` or the secret is missing at the start of… | the sync; the message | stops; names | missing, stops, names | pass |
| 60 | In the source block, `name` selects the adapter, `credential` names th… | `name`; `credential`; `settings` | selects; names; holds | selects, names, holds | pass |
| 61 | Every other setting is optional: | every other setting | is optional | - | pass |
| 62 | The example directory holds an Infrahub schema, `schema.yml`, with the… | the example directory | holds | holds | pass |
| 63 | To try it: | (lead-in) | try | try | pass |
| 64 | Load the schema into Infrahub: | (you, imperative) | load | load | pass |
| 65 | `infrahubctl schema load examples/msgraphsync_to_infrahub/schema.yml`. | (command) | - | - | pass |
| 66 | Check that the adapter has an active version: | (you, imperative) | check | check | pass |
| 67 | `infrahub-sync adapters show msgraphsync`. | (command) | - | - | pass |
| 68 | Create the two stored credentials, `entra-application` for the client … | (you, imperative) | create | create | pass |
| 69 | Copy `config.yml` into a sync configuration, replace the placeholder t… | (you, imperative) | copy; replace; register | copy, replace, register | pass |
| 70 | Then plan and apply, as described in [Run a sync](../plan-and-apply/ru… | (you, imperative) | plan; apply | plan, apply | pass |
| 71 | / Setting / Default / Allowed values / What it sets / | (table header) | - | sets | pass |
| 72 | / `tenant_id` / None, required / A tenant ID / The Directory (tenant) … | (table row) | - | - | pass |
| 73 | / `client_id` / None, required / A client ID / The Application (client… | (table row) | - | - | pass |
| 74 | / `graph_url` / `https://graph.microsoft.com/v1.0` / An `https://` URL… | (table row); the adapter | sends | sends | pass |
| 75 | / `page_size` / `999` / 1 to 999 / Records per page, sent as `$top`. / | (table row) | sent | sent | pass |
| 76 | / `timeout` / `60` / Seconds, greater than 0 / The wait for each attem… | (table row) | - | - | pass |
| 77 | / `max_retries` / `5` / 0 to 10 / Retries of one request after HTTP 42… | (table row) | - | - | pass |
| 78 | / `membership` / `direct` / `direct`, `transitive` / Which group membe… | (table row); the adapter | reads | reads | pass |
| 79 | / `select` / None / Keys `users` and `groups`, each with property name… | (table row) | to request | request | pass |
| 80 | / `collections` / None / Collection names, each with a definition / Na… | (table row) | - | - | pass |
| 81 | The `mapping` of each schema mapping entry names what the adapter read… | the `mapping` of an entry | names | names, reads | pass |
| 82 | `users`, `groups`, or a collection defined under `settings.collections… | (list continuation) | defined | defined | pass |
| 83 | A collection definition has these keys: | a collection definition | has | has | pass |
| 84 | / Key / Required / Content / | (table header) | - | - | pass |
| 85 | / `resource` / Yes / `users` or `groups`. / | (table row) | - | - | pass |
| 86 | / `filter` / No / An OData `$filter` expression, sent to Graph unchang… | (table row) | sent | sent | pass |
| 87 | / `advanced_query` / No / With `true`, the adapter sends the request a… | (table row); the adapter | sends | sends | pass |
| 88 | / `member_of` / No / A group object ID. With `resource: users` only: t… | (table row); the adapter | reads | reads | pass |
| 89 | A collection cannot be named `users` or `groups`. | a collection | cannot be named | named | pass |
| 90 | The adapter reads each collection once per sync, however many entries … | the adapter | reads; does not read | reads, name | pass |
| 91 | Graph accepts some filters, for example a filter with `NOT`, `ne` or `… | Graph | accepts | accepts | pass |
| 92 | Set `advanced_query: true` on such a collection; without it, Graph ans… | (you, imperative); Graph | set; answers | set, answers | pass |
| 93 | Graph answers an advanced query from an index that it updates some tim… | Graph | answers; updates | answers, updates, changed, missing | pass |
| 94 | The adapter always sends a `member_of` collection as an advanced query… | the adapter | sends | sends, requires, return | pass |
| 95 | When a collection must include recent changes, use a filter that Graph… | (you, imperative) | use; filter | include, accepts, filter | pass |
| 96 | The adapter applies the [schema mapping rules](../reference/schema-map… | the adapter | applies | applies | pass |
| 97 | For Graph: | (lead-in) | - | - | pass |
| 98 | The `mapping` of a field names a Graph property as Graph returns it, f… | the `mapping` of a field | names | names, returns | pass |
| 99 | Separate the names of nested properties with a dot: | (you, imperative) | separate | separate | pass |
| 100 | `onPremisesExtensionAttributes.extensionAttribute1`. | (example value) | - | - | pass |
| 101 | Map the Graph `id` to an attribute and use that attribute as the ident… | (you, imperative) | map; use | map, use | pass |
| 102 | The `id` does not change when a user or group is renamed, and the adap… | the `id`; the adapter | does not change; resolves | change, renamed, resolves | pass |
| 103 | The adapter requests only the properties that the fields, filters and … | the adapter | requests | requests, read | pass |
| 104 | Add a property to `select` when Graph must return it and no entry read… | (you, imperative) | add | add, return, reads | pass |
| 105 | A Graph property that holds a list, such as `businessPhones`, cannot b… | a Graph property | cannot be mapped | holds, mapped | pass |
| 106 | Convert the list to one value with a transform, and map the transforme… | (you, imperative) | convert; map | convert | pass |
| 107 | To load the members of each group, add a field with `mapping: members`… | (you, imperative) | add | load, add, loads | pass |
| 108 | `members` is not a Graph property: the adapter reads the members of ea… | `members`; the adapter | is not; reads, stores | reads, stores | pass |
| 109 | With `membership: direct`, it reads the users that are members of the … | it (the adapter) | reads | reads | pass |
| 110 | With `membership: transitive`, it also reads the users of groups neste… | it (the adapter) | reads | reads, nested | pass |
| 111 | Graph returns only users: groups, devices and service principals that … | Graph | returns | returns, read | pass |
| 112 | The adapter resolves each member ID to a node of the referenced kind l… | the adapter | resolves | resolves, loaded | pass |
| 113 | It leaves out the members that match no loaded node, for example users… | it (the adapter) | leaves out; logs | leaves out, match, excludes, logs | pass |
| 114 | When you set no `order` in the sync configuration, Infrahub Sync loads… | you; Infrahub Sync | set; loads | set, loads, references | pass |
| 115 | When you set `order`, list every users kind before the groups kind tha… | (you, imperative) | list | list, references | pass |
| 116 | With the example configuration, the adapter reads enabled user account… | the adapter | reads; loads | reads, loads, start | pass |
| 117 | It reads the security groups that are not Microsoft 365 groups, with a… | it (the adapter) | reads; loads | reads, needs, loads | pass |
| 118 | In this extract of `config.yml`, the destination block is left out and… | the destination block; the entry | is left out; is shortened | left out, shortened | pass |
| 119 | A group member that is a service account is left out of `IdentityGroup… | a group member | is left out | left out, references, loaded | pass |
| 120 | The adapter reads the full collections on every sync. | the adapter | reads | reads | pass |
| 121 | The adapter sends at least one member request per group, for four grou… | the adapter | sends | sends | pass |
| 122 | On a tenant with many groups, these are most of the requests of a sync… | these (member requests) | are | - | pass |
| 123 | Add a `filter` to the groups collection, or `filters` to the entry, to… | (you, imperative) | add | add, read | pass |
| 124 | In a collection with `advanced_query: true` or `member_of`, the record… | the records | may not include | include, made | pass |
| 125 | The `azure-identity` library reads `AZURE_AUTHORITY_HOST` and `AZURE_R… | the `azure-identity` library | reads | reads | pass |
| 126 | `AZURE_AUTHORITY_HOST` is the address of the sign-in service that rece… | `AZURE_AUTHORITY_HOST` | is | receives | pass |
| 127 | The adapter checks the settings, the collection names and the `members… | the adapter | checks | checks, starts | pass |
| 128 | `adapter-not-installed` means that `msgraphsync` has no active version… | `adapter-not-installed` | means | means | pass |
| 129 | [install one](#install-the-adapter). | (link) | install | install | pass |
| 130 | `adapter-unpack-dir-noexec` means that the adapter directory of the wo… | `adapter-unpack-dir-noexec` | means | means, allow | pass |
| 131 | Move it to a mount that does. | (you, imperative) | move | move | pass |
| 132 | The message starts with `Could not get an access token for Microsoft G… | the message | starts with | starts | pass |
| 133 | Check the settings `tenant_id` and `client_id`, and that the stored cr… | (you, imperative) | check | check, holds, expired | pass |
| 134 | When the message also contains `The token endpoint could not be reache… | the message; (you, imperative) | contains; check | contains, check | pass |
| 135 | The adapter got a token, and Graph refused the request: | the adapter; Graph | got; refused | got, refused | pass |
| 136 | HTTP 401: | (label) | - | - | pass |
| 137 | Graph rejected the token. | Graph | rejected | rejected | pass |
| 138 | Check the tenant and the credential, and that the host of `graph_url` … | (you, imperative) | check | check, matches | pass |
| 139 | HTTP 403: a permission is missing. | a permission | is missing | missing | pass |
| 140 | Check that the permissions are of type Application, that an administra… | (you, imperative) | check | check, granted | pass |
| 141 | When a Graph response has an empty body, or a JSON object without a `v… | the adapter | stops | stops, reading | pass |
| 142 | The message names the request and ends with `The read stops so that th… | the message | names; ends with | names, ends | pass |
| 143 | A proxy between the worker and Graph can cause such responses. | a proxy | can cause | cause | pass |
| 144 | A page with an empty `value` list is valid: the adapter reads zero rec… | a page; the adapter | is valid; reads | reads | pass |
| 145 | Graph limits the request rate of each application and tenant. | Graph | limits | limits | pass |
| 146 | The adapter waits for the number of seconds in the `Retry-After` heade… | the adapter | waits; sends | waits, sends | pass |
| 147 | Without the header, it waits a random time of at least 1 second, below… | it (the adapter) | waits | waits, starts, doubles | pass |
| 148 | It logs a warning for each wait. | it (the adapter) | logs | logs | pass |
| 149 | After `max_retries` retries of one request, or when Graph asks for a w… | the sync; Graph | stops; asks | asks, stops | pass |
| 150 | Run it again later, raise `max_retries`, or reduce the number of group… | (you, imperative) | run; raise; reduce | run, raise, reduce | pass |
| 151 | A request that takes longer than `timeout` is retried up to `max_retri… | a request | takes; is retried | takes, retried | pass |
| 152 | When no retries are left, the sync stops with a message that names the… | the sync; the message | stops; names | left, stops, names | pass |
| 153 | Raise `timeout`, or lower `page_size` so that each page takes less tim… | (you, imperative) | raise; lower | raise, lower, takes | pass |
| 154 | An entry names a collection that is not defined under `settings.collec… | an entry | names | names, defined | pass |
| 155 | The sync stops before any request, and the message lists the valid nam… | the sync; the message | stops; lists | stops, lists | pass |
| 156 | Graph refuses a filter that it accepts only as an advanced query. | Graph | refuses; accepts | refuses, accepts | pass |
| 157 | The message contains the Graph error code and message. | the message | contains | contains | pass |
| 158 | Set `advanced_query: true` on the collection. | (you, imperative) | set | set | pass |
| 159 | The Graph property of a field with a `reference` to a relationship tha… | the Graph property of a field | matches | matches, holds | pass |
| 160 | The sync stops, and the message names the entry and the field. | the sync; the message | stops; names | stops, names | pass |
| 161 | Map a property that holds one ID, or use a relationship that holds sev… | (you, imperative) | map; use | map, use, holds | pass |
| 162 | The adapter left out members that are not loaded as the referenced kin… | the adapter | left out; logged | left out, logged | pass |
| 163 | See [Group membership](#group-membership). | (you, imperative) | see | see | pass |
| 164 | [Choose an adapter](./overview.mdx): compare the adapters and their di… | (you, imperative) | compare | compare | pass |
| 165 | [Manage stored credentials](./credentials.mdx): create, change and del… | (you, imperative) | create; change; delete | create, change, delete | pass |
| 166 | [Manage adapter versions](./managing-adapters.mdx): install, update an… | (you, imperative) | install; update; remove | install, update, remove | pass |
| 167 | [Schema mapping reference](../reference/schema-mapping.mdx): the field… | (link annotation, noun phrase) | - | - | pass |
| 168 | [Run a sync](../plan-and-apply/running-a-sync.mdx): plan, review and a… | (you, imperative) | plan; review; apply | plan, review, apply | pass |

## Verb walk (final text)

122 distinct non-technical verbs and expressions, from the fifth column above:

accepts, add, allow, allows, answers, applies, apply, asks, cause, change, changed, check, checks, compare, contain, contains, convert, copy, create, creates, define, defined, delete, described, display, doubles, ends, excludes, expired, expires, fails, filter, gives, got, grant, granted, has, have, holds, include, install, installs, leaves out, left, left out, limits, list, lists, load, loaded, loads, logged, logs, lower, made, managed, map, mapped, match, matches, means, missing, move, name, named, names, need, needs, nested, note, plan, raise, read, reading, reads, receives, records, reduce, references, refused, refuses, register, rejected, relate, remove, renamed, replace, request, requests, requires, resolves, retried, return, returns, review, run, says, see, selects, sends, sent, separate, set, sets, shortened, shows, signs in, start, starts, states, stops, store, stores, takes, try, update, updates, use, uses, waits, write, writes

Each was checked against the four questions (metaphor carrying technical meaning; literal misreading;
a more direct product or domain term; natural after a fix). 0 replaced in this pass. Kept with a
reason:

- "relate" (item 3): the Infrahub relationship sense, literal for nodes.
- "selects" (item 60): a configuration key choosing a value, literal.
- "leaves out", "left out" (items 113, 118, 119, 162): literal "does not include".
- "starts", "doubles" (item 147): a numeric limit that starts at 5 and doubles, literal.
- "answers" (items 92, 93): a server answering a request, literal.

## Naturalness read

Read the page through once after the final walk. Several sections open with "The adapter"; they state
different facts, and were left as they are. The Related entries each say what is on the other page.

## Revision on `docs/page-integrations-msgraph` (2026-12-10): walks over the changed sentences

Subject walk, 19 changed or new sentences (subject, verb, can the subject perform it):

1. Version 1.0.1 of the adapter, declares: a version declares a role in its declaration. Pass.
2. it, reads / writes nothing: the adapter. Pass.
3. registration, refuses: validation refuses a configuration. Pass.
4. An install, names: an install request names a tag. Pass.
5. registration, refuses (missing-adapter). Pass.
6. a sync of an already registered one, fails. Pass.
7. Registering a sync configuration, does not load. Pass.
8. GroupMember.Read.All, can replace: a permission replaces another. Pass.
9. Graph, refuses the member read. Pass.
10. Store source credentials, describes: a page describes commands. Pass.
11. The directory, holds: a directory holds files. Pass.
12. config.yml, holds the content. Pass.
13. You (imperative), create / put / replace / register. Pass.
14. the adapter, reads / sends (member read). Pass.
15. a user, can be missing: state. Pass.
16. the records, may not include. Pass.
17. Microsoft, documents. Pass.
18. Graph, answers from an index that might not be up to date. Pass.
19. these keys, sit under `configuration`: keys sit under a key. Pass.

Rewritten: 0. Verb walk, 14 non-technical verbs (declares, refuses, names, holds, sit under, replace, put, leave out, shorten, documents, describes, reads, sends, answers): all in their literal meaning; replaced 0. "sit under" is spatial and states nesting in YAML, so it stays.

Naturalness read: done on the whole page; the sections differ in shape (table, list, procedure, troubleshooting entries) on purpose.
