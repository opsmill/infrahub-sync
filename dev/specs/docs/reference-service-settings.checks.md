# Checks: Service settings

Page: `docs/docs/reference/service-settings.mdx`. Sentence groups walked: 19 (the tables hold one row for each variable; each row is a definition whose subject is the variable). Non-technical verbs listed: 9. Rewrites after the walks: 0.

## Subject and verb walk (prose)

1. This page / lists the settings - layout-referential; kept as the single orientation sentence of a reference page
2. A Docker Compose installation / reads `.env`; A change / applies after you recreate; `docker compose restart` / keeps the environment - ok
3. A value outside the accepted values / stops `sync-api`; the message / names the variable and never shows the value - ok
4. Some names / differ; The Compose file / passes these values on; Each row / gives the name - ok
5. Three credentials / have no default; Compose / stops; the message / names - ok
6. Changing the key / is not supported; every stored credential / must be entered again; An administrator / stores - ok
7. `sync-api` / applies the password, removes it; To change it, see (imperative) - ok
8. The services / use these credentials between themselves; An empty value / counts as unset and takes the default - ok
9. The defaults / are written in a public file; set a random value (imperative); PostgreSQL / sets the password only when it creates the role; A password / must be URL-safe; Hexadecimal output / is URL-safe; To use another password, set (imperative) - ok
10. The Compose file / does not publish the Prefect port (in a table cell); Run responses and the CLI / link each flow run; Empty / turns the links off; The Sync API / refuses to start - ok
11. `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` / is no longer read; A process / starts and ignores it - ok
12. The API and the CLI / refuse every change; Its password and its token / change only through the variables (they are changed; "change" is intransitive for a value; kept, source wording)
13. The service / reads no access key ... It / uses the standard chain; The Compose file / maps; When a Sync service starts, it / creates the schema; the database role / needs privileges - ok
14. The Sync API / reads the variable each time; run (imperative); The cases / are in (link) - the cases "are in" a page: location phrase; kept
15. Remaining table cells: each states what a setting sets; "A component that does not answer in time / is reported down" - ok
16. These settings / control how sync-api and sync-worker install - ok; The Compose file / sets only one variable; the services / run with the defaults; To change a limit, set it (imperative)
17. A limit / is a whole number; Any other value / stops; and makes each run fail - ok
18. These settings / are not service settings; Set them (imperative)
19. `INFRAHUB_SYNC_API_URL` / has a second use; each worker / reads it; The row / describes - ok

## Verb walk

applies (a change applies after...), keeps (the environment), stops (a process), takes (the default), ends (a session), binds (an address to a port), reaches (a container), counts as (unset), carries (removed), maps (a variable). Literal in each case. Count: 9 listed, 0 replaced ("reaches the container as" is the source's wording for how a value passes; kept).

## Naturalness read

Read once; the page is a series of tables with short lead sentences, each opening with what the group contains.

## Absence questions

- The situation: an administrator writing `.env` or changing one setting; the first section tells where to set a value and when it applies.
- The reader can decide: which variable controls a behavior and what it accepts. Helm values are missing (TODO in the page).
