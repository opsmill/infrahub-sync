# Checks: Write a sync configuration

Page: docs/docs/mapping/write-a-configuration.mdx (110 lines). Prose sentences outside code, tables and headings: 58 walked (numbers 3 to 64 of the extraction, link-only list items counted with their sentence).

## Subject walk (58 sentences; the subject can perform the verb in all but the 4 listed as rewritten or kept with a reason)

- A sync configuration is (definition); the file names (a file declares names; kept, a definition); You write, register (reader); every later sync reads (yes); A V2 `config.yml` does not work (yes); convert, start, choose, store, prepare (reader imperatives).
- "Registration loads no schema": the registered file loads nothing; a registration step does not perform a load, but the sentence states a property of registration. Kept, sourced to `prepare-the-schema.mdx` line 5.
- This sync configuration maps (kept: the file contains the mapping); Prepare the Infrahub schema holds (link text, a page); The repository holds (yes).
- You write (reader); `format_version` accepts only `1` (yes); a `credentials` key is refused (passive; Infrahub Sync refuses; kept, the refusal point is the file parser, `configuration/models.py` 251-275); The code accepts (yes); no guide describes (a guide does not describe: rewritten earlier from "the page"); The `configuration` key holds; The file holds no token; The reference lists; the Sync service accepts and does not use (yes).
- `name` selects (kept, source wording); A destination is; A source is; Registration refuses a block (the registration step refuses; kept); `url` is; the worker runs, `localhost` there is; Environment variables do not replace it (yes); register (reader); `credential` names; `settings` holds; `settings.branch` is optional, the file declares, every run writes (yes).
- Each block names (yes); A Credential Manager or an administrator creates (yes); the file never holds (yes); registration refuses (kept); A block ... names none; Store source credentials describes (page).
- Infrahub Sync writes (yes); TestingSite nodes are written (passive, the sync writes; kept); `site` references (yes); Add (reader); Automatic write order describes (page).
- A plan lists (yes); Applying a plan writes the creates and never applies a deletion (the apply performs it; kept); The plan lists (yes); Deletes in a plan describes; Add (reader); `SKIP_UNMATCHED_SRC` removes the creates (a flag removes operations from the plan; kept, same wording as `reference/config.mdx`); `SKIP_UNMATCHED_DST` is always in effect; no flag makes an apply delete (yes).
- Two rules come from the destination schema; a sync configuration registers without an error (yes); Identifiers must be unique; Infrahub Sync keys (yes); `TestingDevice` is unique by `name` (property); two Nautobot devices are one node (yes); The plan lists, leaves out (yes); Filter, build (reader); Records ... are listed (passive, the plan lists; kept).
- A Dropdown attribute takes one of the choices (an attribute accepts a value; kept); Validation reports (yes); The plan reports, leaves out (yes); Translate (reader).
- Validate, Add, Register, Create (reader imperatives); To map ..., see (reader).

Rewritten in this round: 4 (the top-level keys sentence "The file has two top-level keys" became "You write two top-level keys" plus the accepted extra keys; "unique under the uniqueness constraint of the kind" became "unique for each node" with the key rule; "the source and the destination in full" became "the destination in full"; the Nautobot `status` sentence became a pointer).

## Verb walk (31 non-technical verbs and expressions; 0 replaced this round, 1 replaced earlier)

holds (x6; "contains" in its literal sense; kept), names (x3; "states the name of"; kept, the YAML key is `name`), selects (adapter by `name`; source wording), reaches ("a container can reach" an address; literal network sense), replace ("replace the computed order"; literal: the list is used instead), write (x many; literal), keys ("keys each planned node"; the word `key` is the product term in `map-data.mdx`), leaves out (plan term, `reference/cache-layout`, `problems.py`), filter, translate (a transform converts values; kept, literal), build a unique name, register, convert, validate, start (a new file), come from ("rules come from the destination schema"; literal: the schema defines them), follow (a rule), loads, applies, removes, changes (what a plan contains), accepts, refuses, lists, describes, declares, are written, is in effect (kept, `resolve_effective_diffsync_flags`), stay unique (replaced by "must be unique for each node").

## Mechanical

- `uv run rumdl check`: 0 issues. `vale`: 0 errors, 0 warnings. Manual word check for simple, simply, easy, easily, just: 0 matches.
- Terminology: sync configuration (never "package" or "project"), Credential Manager, Adapter Manager not named, Dropdown, human-friendly ID, `configs check`, `configs version`, `configs convert` checked against `infrahub_sync/cli.py` (check at 1202, convert at 1305).
