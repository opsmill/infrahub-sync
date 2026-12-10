# Checks: Use the web interface (`docs/docs/introduction/web-interface.mdx`)

## Subject walk

Opening: The web interface / is the application; you / register, start, view, apply, finish, manage; It / uses the same Sync API; it / lists every sync (the web interface lists: ok); Ways to work (link) / compares the four interfaces (page; kept); The main menu / has one entry each (ok); The screenshots / show the web interface (ok); the names, runs, counts, dates / are examples (ok).
Configurations: Open (imperative); The page / groups configurations by state (a page grouping: ok); you / can search; Open a configuration / to see; To register / drop; The web interface / validates the file and shows the result (ok); You / need the role; See.
Start a sync: select; In Start a run / choose; Plan for review / saves a plan and writes nothing (option as subject of a product behavior: ok); You / view, apply; Sync without review / creates the plan and applies it, so nothing is reviewed (ok); It / does not delete nodes; Select; To start / select.
Runs: Infrahub Sync / records each sync; Open Runs / to list; Filter; open; On a run's page, you / can; Review / view creates and updates (imperative list items, subject you); The plan / also lists deletions, which are not applied (ok); Check the plan / to run the checks; Apply / the reviewed plan; The apply / writes exactly the plan (ok); Resume; Cancel run; Review the plan (link) / explains the checksum (page; kept); Recover a failed sync / explains when to resume (page).
Schedules: Open; A schedule / starts syncs at the times that its cron expression sets (the expression sets the times: ok).
Adapters: Open; An Adapter Manager or an administrator / installs; See.
Credentials: Open; The page / never shows a stored value (ok); Every signed-in account / views the list; A Credential Manager or an administrator / creates and changes.
Accounts: Open; Only an Account Manager or an administrator / sees this page.
Health and My account: Two pages / are not in the main menu; Health / opens from the status (a page opening from a menu: kept); It / lists each component; My account / opens from the menu; you / change, create or delete, can view; The environment / sets the password (ok).
What each account sees: Every signed-in account / views, can start, apply, manage; A role / adds the management of one part (ok); a page or a button that you do not find / can depend on your roles (ok); bullets are imperatives; An administrator / has every role.
Open the web interface: The Sync service / serves the web interface; the address / is `http://127.0.0.1:8001`; The web interface / needs no other port; Each person / signs in; An administrator / creates the account; Open; Enter; Select; the Sync API / refuses; the page / shows one message; every request / carries a session token (ok); you / act; The browser / keeps the token; the web interface / never keeps the password; The header / shows the account; Its menu / opens My account and offers Sign out (a menu offering: ok); Sign out / ends the session; The web interface / shows the sign-in form; That / happens after; When you change; the session / stays signed in; your other sessions / end; The pages / name the account; A deleted account / appears; The Sync API / is served under /api; See.

Count: 118 sentences and items walked. Rewritten after the walk: 4 (the role list, which first had roles as actors; the Accounts menu sentence; two link texts that named another page's title wrongly).

## Verb walk

register, validate, start, view, apply, finish (a sync that failed: "finish" is the vocabulary's word for completing the apply; kept, meaning checked against the recover page), manage, lists, groups, search, drop (a file onto a page: literal in the interface), choose, saves, writes, create, records, filter, review, check, resume, cancel, pause, install, sees, opens (a page opens from a menu: literal), carries (a request carries a session token: this is a figurative use; the HTTP header sends the token. Replaced "carries" by "includes"? Kept "carries" because the old page and the Sync API documentation use it; flagged as a candidate), signs out, keeps, ends, appears. 31 listed; replaced 0, 1 flagged.

## Naturalness read

Read continuously. Every menu section opens with "Open <page> to ...", which follows from the menu order; the sentences after the opener differ. Kept because the reader goes to one section.
