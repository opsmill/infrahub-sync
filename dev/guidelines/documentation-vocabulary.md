---
title: "Documentation vocabulary"
---

## Documentation vocabulary

This list gives the terms that the Infrahub Sync documentation uses, what each term means, and how to use it
on a page. Writers and reviewers check pages against this list, and so does the OpsMill docs writing skill.

### How to use this list

- Use one term for each part of Infrahub Sync and for each action, on every page, in titles, headings and
  text. The reader then recognizes the same part or the same action from page to page.
- Where the choice of a term needs a reason, the list gives it. If a sentence sounds unnatural with the
  term, rewrite the sentence.
- When a page tells the reader which button to click, which command to run or which field to read, write
  the name exactly as Infrahub Sync shows it, even when it uses a different word from this list. Under
  "Names in Infrahub Sync", a term lists the names that use a different word, and where the reader finds
  them.

### The sync configuration

#### Sync configuration

- Meaning: the YAML or JSON file that describes one sync. It names the source system and the destination,
  with their settings, and the stored credentials that the sync uses. It also contains the mapping. The
  reader writes the file and registers it with Infrahub Sync.
- How to use it: write "sync configuration" the first time a page mentions the file. After that,
  "configuration" is enough. Do not write "sync project", "package" or "configuration package", which are older names
  for the same file.
- Names in Infrahub Sync:
    - Configurations, the page in the web interface;
    - `configs`, the group of CLI commands;
    - `configuration`, the CLI argument and the API field that hold the file;
    - `sync-configuration.yml`, the file name in the examples.

#### Version

- Meaning: a copy of a sync configuration that Infrahub Sync stores when the reader registers the file. A
  version cannot be changed. To change a sync, the reader registers the changed file, and Infrahub Sync
  stores it as the next version.
- How to use it: write "version". Infrahub Sync uses the word "revision" for something else: a new value of
  a stored credential.
- Names in Infrahub Sync: `registry_version`, the API field that holds the version.

#### Validate

- Meaning: check a sync configuration for errors before a sync uses it. The CLI command `configs check`
  checks a file that is not registered yet. The command `configs validate` checks a version that is already
  registered.
- How to use it: write "validate" for both commands, and name the command that the reader runs. Do not
  write "verify" for this action, because verifying is a check of a plan.

#### Mapping

- Meaning: the part of a sync configuration that says which records of the source system become which
  nodes in Infrahub, field by field. The mappings are under the `schema_mapping` key, one entry for each
  Infrahub kind.
- How to use it: write "mapping".
- Names in Infrahub Sync: `schema_mapping`, the key in the sync configuration.

### Syncs and plans

#### Sync, and run

- Meaning: a sync reads data from the source system and creates a plan of the changes. When the plan is
  applied, the sync writes the changes to the destination. Infrahub Sync records each sync as a run.
- How to use it: write "sync" in titles, headings and text, for example "start a sync", "a scheduled sync"
  and "the log of a sync". Write "run" only where the page names the Runs page, the `runs` CLI commands or
  the `/runs` API routes, because those names use "run".
- When a page describes the `sync` CLI command or the "Sync without review" option in the web interface, say
  that it creates the plan and applies it in one step, with no review of the plan.

#### Plan

- Meaning: the list of changes that a sync will write: every node that it will create or update, and every
  relationship that it will change. Infrahub Sync calculates and saves the plan before it writes anything.
  The plan also lists deletions, and the records that the sync left out. Applying the plan writes the
  creates and updates of the saved plan, without change, and does not apply the deletions.
- How to use it: write "plan". Write "saved plan" when the page needs to say that Infrahub Sync stores the
  plan and applies it without change. Do not write "preview" or "diff". The plan already shows the changes
  before they are written, so a second name would make the reader look for a second, different list.

#### Left out, and kept

- Meaning: when a record from the source system has a problem, the sync leaves the record out of the plan,
  and the plan gives the reason. Records that depend on a left-out record through a required relationship
  are left out too. Before a person
  applies a plan that leaves out records, they confirm that they reviewed those records.
- A record whose only problem is a missing peer on an optional relationship is kept: the sync writes the
  record without that relationship.
- How to use it: write "left out" only for records that the sync leaves out because of a problem. A
  `filters` rule in the sync configuration also removes records, but on purpose: write that the filter
  excludes those records.

#### Problem, and finding

- Meaning: a problem is the reason why a plan leaves out a record. A finding is an error or a warning that
  validation reports about a sync configuration.
- How to use it: write "problem" for a plan and "finding" for validation, as Infrahub Sync does.

#### Deletion

- Meaning: when the sync read both the source system and the destination in full, and a node in Infrahub
  no longer has a record in the source system, the plan lists a deletion for that node. When either read
  was not complete, the plan lists no deletions.
- How to use it: write "deletion". Say in plain words whether Infrahub Sync applies the deletion, for
  example "the plan lists the deletion and does not apply it".
- Names in Infrahub Sync:
    - "Not deleted", on the page of a sync in the web interface;
    - "deletes listed, not applied", on the Runs page in the web interface;
    - "(not executed)", in the CLI output;
    - `deletes_not_executed`, the API field.

### Actions on a plan

#### Verify

- Meaning: run every check that Infrahub Sync runs before it applies a plan, without writing anything.
- How to use it: write "verify". Do not write "validate" for this action, because validating is a check of
  a sync configuration.
- Names in Infrahub Sync: "Check the plan", the button on the page of a sync in the web interface.

#### Apply

- Meaning: write the saved plan to the destination, which creates and updates the nodes and relationships
  that the plan lists. Applying does not read the source system again.
- How to use it: write that a person reviews the plan and then applies it. Do not write that a plan is
  approved: Infrahub Sync has no approval step, and in Infrahub, "approved" describes a Proposed Change.

#### Resume

- Meaning: apply the rest of a plan whose apply was interrupted before the end, continuing with the
  operations after the last saved position. A person resumes it after a verify that passes. When the setting
  `INFRAHUB_SYNC_AUTOMATIC_RESUME` is turned on, Infrahub Sync verifies and resumes the apply by itself,
  but only when the worker stopped sending heartbeats or Prefect reported the flow run as crashed. A write
  that failed with its own failure record, or that a person cancelled, is not resumed automatically.
- How to use it: write "resume the sync". Resuming a schedule is a different action: it restarts a schedule
  that a person paused.
- Names in Infrahub Sync: "Resume the sync" for a sync that planned and applied in one step, and "Resume the
  apply" for an apply, the button on the page of a sync in the web interface.

#### Cancel

- Meaning: stop a sync. When the sync has a finished plan that is not applied yet, cancelling the sync also
  means that the plan can no longer be applied.
- How to use it: write "cancel the sync".
- Names in Infrahub Sync: "Cancel run", the button on the page of a sync in the web interface.

### Systems and adapters

#### Source system, and destination

- Meaning: the source system is the system that a sync reads data from. The destination is the system that
  a sync writes data to.
- How to use it: write "source system" and "destination". When the destination is Infrahub, write
  "Infrahub".
- Names in Infrahub Sync: `source`, the key in the sync configuration.

#### Adapter

- Meaning: the code that connects Infrahub Sync to one kind of system, for example NetBox, so that a sync
  can read data from that system or write data to it.
- How to use it: write "adapter". "Integrations" is the name of the documentation section that lists the
  adapters.

#### Record

- Meaning: one entry that the source system returns, for example one device in NetBox.

#### Human-friendly ID

- Meaning: the identifier of a node in Infrahub that is made of attribute values, for example the name of a
  device. The values can include attributes of a related node when the schema defines the human-friendly
  ID through a relationship. A sync uses it to find the node that matches a record from the source system.

### Credentials and accounts

#### Stored credential

- Meaning: a token, or a username and password, that Infrahub Sync stores under a name, so that a sync can
  sign in to the source system or the destination. A sync configuration contains the name of the stored
  credential, never its value. A Credential Manager or an administrator creates and changes stored
  credentials. Each change of the value creates a new revision.
- How to use it: write "stored credential" the first time a page mentions it, and "credential" after that.

#### API token

- Meaning: a token that belongs to an account. The CLI and scripts send it to the Sync API to act as that
  account.
- How to use it: write "API token", not "token" alone, because a stored credential can also be a token.

#### Account, and administrator

- Meaning: every person and every script that uses Infrahub Sync does so as an account. An administrator is
  an account with administrator rights. The environment settings of the deployment define the `admin`
  account, and workers use the `worker` account.
- How to use it: write "administrator" for any account with administrator rights, and `admin` only for the
  account with that name.
- Names in Infrahub Sync:
    - `accounts set-level`, the CLI command that gives or removes administrator rights;
    - `actor`, the API field that names the account that performed an action.

#### Role

- Meaning: a role lets an account manage one part of Infrahub Sync. An account can hold any of the four
  roles, alone or together:
    - Configuration Manager: registers sync configurations and their versions.
    - Adapter Manager: installs adapter versions and chooses which version of an adapter is active.
    - Credential Manager: creates, changes and deletes stored credentials.
    - Account Manager: creates and manages accounts, and gives other accounts the roles that the Account
      Manager holds. An Account Manager can change only accounts that are not administrators, are not their
      own account, and hold no role that the Account Manager does not hold. A grant or revocation of a role
      that the Account Manager does not hold, or of their own roles, goes to an administrator as a request.
- Without a role, every account except `worker` can view everything except the values of stored
  credentials, other accounts, role requests and adapter sources, and can plan, verify, apply, resume and cancel the syncs of every account, and manage schedules.
- Some actions need an administrator, whatever roles the account holds:
    - deciding role requests;
    - giving or removing administrator rights;
    - removing adapter versions;
    - managing the Git repositories that adapters are installed from.
- How to use it: write the role names with capital letters, as the web interface does.

### Infrahub Sync and its interfaces

#### Infrahub Sync

- Meaning: the name of the product.
- How to use it: write "Infrahub Sync". "Sync" on its own, with a capital letter, can be read as "a
  sync", so use it only in "Sync API" and "Sync service".

#### Sync API, and Sync service

- Meaning: the Sync API is the HTTP API that the web interface, the CLI and the Python client use. The Sync
  service is the running process that serves the web interface and the Sync API.
- How to use it: write "Sync API" for the API. Write "Sync service" when the page is about the running
  process, for example its address or its settings. On pages that show the steps for each interface in
  tabs, the tab for the API is named "HTTP API".

#### Web interface

- Meaning: the Infrahub Sync application that the reader opens in a browser. The Sync service serves it.
- How to use it: write "web interface". When a page also mentions the web interface of Infrahub, write "the
  Infrahub Sync web interface" and "the Infrahub web interface", so that the reader knows which one to
  open.

#### Worker

- Meaning: the process that runs syncs. Each worker regularly reports that it is running, and the Health
  page in the web interface shows these reports.

#### Prefect

- Meaning: the software that Infrahub Sync uses internally to start syncs and track their progress.
- How to use it: name Prefect only when the reader installs, configures or checks it, for example its
  services in Docker Compose and its settings. In other places, describe what Infrahub Sync does.

### Schedules

#### Schedule

- Meaning: a schedule starts syncs of one version of a sync configuration at the times that a cron
  expression sets.
- How to use it: write "schedule", "scheduled sync" and "cron expression".
- Names in Infrahub Sync:
    - "Cadence", the section of the schedule form in the web interface where the reader sets the times;
    - `--cron`, the CLI option that sets the cron expression.

#### Review branch, and Proposed Change

- Meaning: by default, a scheduled sync writes to a new branch in Infrahub, the review branch, and opens a
  Proposed Change. The team reviews the changes on the Proposed Change in Infrahub.
- How to use it: write "review branch" for the branch, and "Proposed Change" with capital letters, as the
  Infrahub documentation does.
- Names in Infrahub Sync:
    - "Branch review" and "Default branch", the two choices in the schedule form that set where a scheduled
      sync writes;
    - "Review branch", the heading on the page of a schedule that shows the branch and its Proposed Change;
    - `branch-review` and `default-branch`, the same two choices as values of `write_target` in the API;
    - `--write-to-branch-review` and `--write-to-default-branch`, the same two choices as options of the CLI.
