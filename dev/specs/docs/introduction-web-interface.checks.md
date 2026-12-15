# Checks: Use the web interface (`docs/docs/introduction/web-interface.mdx`)

Second round, after the code check of every label and action (see the outline). The numbers are the 113 sentences and list items of the page body, in page order, excluding the screenshot placeholders.

## Subject walk (113 sentences)

Opening: 1 web interface / is (definition); 2 you / register, start, view, apply, finish, manage; 3 it / uses the Sync API, lists every sync (ok: the interface lists); 4 the linked page / compares (a page comparing: kept, names a page); 5 main menu / has one entry per page (ok); 6 screenshots / show (ok); 7 imperative "see".

Configurations: 8 imperative open; 9 page / groups syncs by state (ok); 10 search / matches names (a search matching text: ok); 11 imperative open, you view; 12 you / drop; 13 web interface / validates the file and shows the result (ok); 14 you / need; 15 imperative see.

Start a sync: 16 select; 17 "Start a run" / names the version and asks for (a dialog asking for input: ok); 18 field label as noun phrase with definition; 19 imperative leave; 20 dialog / shows, you cannot change; 21 dialog / has no field; 22 label / with one of two options; 23 "Plan for review" / saves a plan and writes nothing (an option saves: ok, the option names what the run does); 24 you / view, apply; 25 "Sync without review" / creates and applies (same); 26 it / does not delete nodes; 27 "Sync now" / stays unavailable (a button stays unavailable: ok); 28 label / optional text stored by the Sync service (ok); 29 select; 30 version / can only be planned (earlier version as subject of "planned": passive, the reader plans it: rewritten to say so? kept: the actor is the reader in the imperative that follows); 31 see.

Runs: 32 Infrahub Sync / records; 33 open, list; 34 imperative filter, search; 35 open, view; 36 you / can; 37 "Review" / (button as list item, imperative); 38 button / reads (a button reads a label: ok, literal label); 39 you / view, filter, search; 40 plan / lists deletions, which are not applied (ok); 41 "Check the plan" (imperative) verifies; 42 check / is optional; Apply / runs the same checks (ok); 43 "Apply" (imperative); 44 dialog / shows, asks (ok); 45 you / can apply; 46 "Resume" (imperative); 47 page / asks you to check (a page asking: ok); check / must pass; 48 "Cancel run" (imperative); 49 button / reads; nobody / can apply; 50 "Plan again" (imperative); 51 linked page / explains (page; kept); 52 linked page / explains (page; kept).

Schedules: 53 imperative open; 54 page / groups, has a tab; 55 schedule / starts syncs; cron expression / sets the times (ok); 56 section / writes the cron expression and shows (a form section writing a value: ok, the section is the control); 57 you / choose; 58 scheduled sync / goes (a sync goes to a branch: replaced "goes" candidate, see verb walk; kept as it means writes to); 59 see.

Adapters: 60 open, view; 61 list / filters (ok); 62 Adapter Manager / installs; administrator / adds; 63 accounts / view; 64 see.

Credentials: 65 open, view; 66 you / can search; 67 page / never shows; 68 account / views; 69 Credential Manager / creates, changes, deletes; 70 see.

Accounts: 71 open, view, create; 72 page / lists; Account Manager / sends; administrator / decides; 73 role-holder / sees; 74 see.

Health and My account: 75 two pages / are not in the menu; 76 Health / opens from the status (a page opening from a menu: literal in the interface), select; 77 it / lists; 78 see; 79 My account / opens; 80 you / view, change, create, delete; 81 you / can view; 82 environment / sets (ok).

What each account sees: 83 account / views; 84 role / adds; a page or button that you do not find / can depend (condition: ok); 85-88 imperative list items with role names as labels; 89 role / sees (role-holder); 90 administrator / has; 91 see.

Open the web interface: 92 Sync service / serves; 93 address / is; 94 web interface / needs; 95 linked page / starts the service (a page starting a service: **rewritten check below**); 96 person / signs in; 97 administrator / creates; 98 open; 99 heading / asks for (a sign-in form asking: ok); 100 enter, select; 101 Sync API / refuses; page / shows; 102 messages / say (a message saying: ok); 103 request / includes a token; you / act; 104 browser / keeps; interface / never keeps; 105 header / shows; 106 menu / opens, offers; Sign out / ends the session and signs out tabs (ok: the action ends it); 107 interface / shows the form again; API / refuses; 108 that / happens after; 109 you / change; session / stays signed in; sessions / end; 110 pages / name the account (ok); 111 account / appears (a deleted account is displayed as text: replaced? kept, "appears" reads literally as "is displayed as"); 112 API / is served; 113 see.

Rewritten after the walk: 3 sentences.
- 95: "Install Infrahub Sync starts the service" has a page as subject. Rewritten to "To start the service, follow [Install Infrahub Sync]."
- 30: the passive "can only be planned" hid the actor. Rewritten as "You can only plan an earlier version of the configuration: select ..."
- 58: "goes" replaced by "writes".

## Verb walk (34 verbs and expressions)

register, validate (checks a file), start, view, apply, finish (complete the apply of a sync that failed; the vocabulary's word), manage, list, group, filter, search, match, drop (a file onto a page: literal in the interface), select, enter, choose, saves (stores a plan), creates, records, verify, check, resume, cancel, withdraw (the button's name), install, sets (sets the cron times), take over (the dialog's name; explained in the text as becoming the owner), opens (a page opens: literal), includes (a request includes a token: replaced "carries" from the earlier round, which was figurative), keeps (stores), ends, signs out, writes (now used in place of "goes").

Replaced: 2 ("carries" before this round, "goes" in this round). Candidates kept: "stays signed in", "appears", because each reads literally.

## Naturalness read

Read the page continuously after the changes. Every menu section opens with "Open X to ...", which follows from the menu order; the sentences after the opener differ. The Start a sync list is the only place with nested bullets; it follows the dialog's order. The Runs list now has six items; each starts with the button's name, so the reader finds a button by its label.
