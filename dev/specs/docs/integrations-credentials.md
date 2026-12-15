# Outline: Store source credentials (`docs/docs/integrations/credentials.mdx`)

Plan entry: plan.txt line 1200 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/rewrite-integrations`, built on `origin/docs/v3-sidebar-sections`.

## Decision (Step 0, 2 and 3 gates, written in place of the user)

- Kind of work: reorganizing an existing page, rewritten as a how-to. Scope chosen: the fuller rework, because the page held three sections that the plan moves (the `worker` account, the encryption key, the earlier format) and had no tabs for the interfaces. Recommendation reason: the how-to steps were behind 130 lines of operator material.
- Route: Step 1, 2, 2.7, 3 (no outline from the user), then draft.
- Pull request: not opened. The coordinator merges the branch into #476.
- Placement: Integrations section, how-to page (navigation map: Design and Integrate, "Integrations"; the Sync site owns its pages).
- What research changed:
  - The plan says "an administrator" creates credentials. The code has a Credential Manager role with `manage-credentials` (`infrahub_sync/service/credential_routes.py:7`, `infrahub_sync/product_store/store.py:295`), so the page names Credential Manager or administrator.
  - The `worker` account and the encryption key already have a page: `deploy/security/secrets.mdx` ("Protect the worker token", "Keep a copy of the encryption key"). They leave this page, and inbound links move there.
  - The earlier-format steps exist in `deploy/install/configure.mdx` ("Upgrade from a release that read `INFRAHUB_SYNC_CREDENTIAL_*`"). The section leaves this page as the plan says, and inbound links move.
  - Webex and Microsoft Graph credential fields come from the adapter declarations: `webex` needs `token`; `msgraphsync` needs `token`, which holds the client secret (`tests/fixtures/maintained_adapters/webex/infrahub-sync-adapter.json`, `.../msgraphsync/infrahub-sync-adapter.json`, `credential_fields.fixed`).

## Reader and situation

- Reader: a Credential Manager or administrator who sets up a sync, or a person who writes a sync configuration and needs a credential name.
- Reader question: how do I give a sync the token or password for my source system and for the destination without putting it in a file?
- Why-layer (reasoned, labelled in the page with a TODO): a V2 sync configuration held tokens, teams keep such files in version control, so the page shows how to store each value once and change it without registering a new version. Plan sources: `examples/device42_to_infrahub/config.yml` lines 7-10; capabilities page "Store credentials encrypted". No source describes the situation.

## Sections (every line is something the page states)

1. Opening: what a stored credential is and what the sync configuration holds (definition). Source: old page lines 5-13; `infrahub_sync/product_store/models.py:1052`.
2. What a credential holds: the three field sets, 1 to 4,096 characters (`credential_actions.py:151`), the fields each adapter needs in a table that now includes `webex` and `msgraphsync` (declarations above), and `credential-not-used`.
3. Who can change, view and use a credential (anchor `who-can-use-a-stored-value` kept): list and view for every signed-in account; create, set, describe, delete for a Credential Manager or an administrator; no value is returned; the Configuration Manager trust note; link to the worker account page.
4. Create a credential, four interface tabs (web labels from `frontend/src/features/credentials/CredentialForm.tsx` and `fields.ts`; CLI from `reference/cli.mdx`; Python from `reference/python-api.mdx`; HTTP from `reference/sync-http-api.mdx` "Credential routes for accounts"). Heading keeps the anchor `create-a-credential`.
5. Name a credential in a sync configuration: the `credential` key, the refusal rules, new version for a different name, no new version for a new value.
6. Change a value, four tabs. A new revision; the next stage uses it, also for a saved plan.
7. Delete a credential, four tabs, and the `credential-in-use` refusal with the steps to unblock it.
8. View the revision a run used: "Credentials used" on a run's page, `runs show`, `credentials_used`.
9. When a run cannot get its values: the four codes plus the failures after the run started; links to the secrets page for the key and worker token.
10. Related pages, each with a sentence.

## Left out on purpose

- The `worker` account and the encryption key: `deploy/security/secrets.mdx`.
- The earlier credential format: `deploy/install/configure.mdx`; the plan removes it from this page.
- Reading credentials from a team's secret store (INFP-780): planned for 3.x, not built, so not mentioned.
- Credentials for a destination other than Infrahub: not known (see questions file).

## Length

Plan: 90 to 130 lines. The old page had 401.

## Round 2 pass (Steps 0 to 3 gates written in place of the user)

Work: reorganizing and checking an existing how-to page. Scope: fix what the code contradicts; keep the structure and the anchors `who-can-use-a-stored-value` and `create-a-credential`. Placement unchanged.
Findings fixed, each against the code:
- The HTTP examples put the token in the `jq` command line (`--arg`), which contradicted the sentence above them. Now `env.NETBOX_TOKEN`.
- The `credentials delete` error example lacked the `run_id`, `mutation_id` and `message` lines. Output taken by running the CLI test fixture.
- The settings the worker fills are `token`, `username`, `password`, `auth`, `api_key` and `client_secret` (`configuration/models.py:49`, adapter declarations); the page named three.
- Description: up to 500 printable characters, refused when it holds a value (`product_store/models.py:1046`, `credential_models.py`, `credential_actions.py:856`).
- List and view commands added to the permissions section (`cli_credentials.py:223,242`).
- Configuration Manager note now says what registration checks (`credential_admission.py:105`) and drops the claim that the worker sends the value.
- Web: non-managers see a request to ask a Credential Manager (`CredentialRefusal.tsx:60`).
- Failure cause list adds unset worker variables (`failure_cause.py:781`).
Table checked against `opsmill/infrahub-sync-adapters` origin/main declarations: unchanged. `djangorestapi` is declared there and documented nowhere: left out.
Rules read since last gate: all files in the Start, Research, Plan, Draft, Build (step-6, step-8) and Ship rows, plus step-2.5 and `_checklist.md`. Not read: step-5-sidebar and step-7-redirects (no sidebar or URL change).
