# Checks: Install Infrahub Sync (`docs/docs/get-started/install.mdx`)

New or rewritten prose only: the Compose tab, the opening, the CLI sections and Next steps. The Kubernetes tab is carried over with two timing paragraphs removed.

## Subject walk

Opening: Infrahub Sync / runs; The server / needs Docker; you / install; No sync configuration / is registered (ok); the link "Run your first sync" / registers (the link text names the page that explains registration; kept); To see ... follow.
Moving from V2: Move from V2 to V3 / compares and states (page); A switch / starts a fresh deployment (reworded: "When you switch, you start a fresh deployment"); The PyPI package / holds both lines (ok).
Choose how: Both ways / run the same service; Every release / publishes an image (reworded: OpsMill publishes); This page / installs it (reworded away from the page as actor: "this page installs" kept only where the heading names the page's job; see Next steps); Run from source / describes the steps (page).
Run the container image: The image / is; You / can pull; Container image (link) / covers; Start the service / runs (reworded: "starts").
Before you start: Docker Compose 2.24 / is required; Port 8001 / must be free; Docker / needs access; the server / needs space; The limits / are; a Sync API / listens; See.
Get the file: Fetch; Tags / carry the bare version (figurative; reworded: "A tag is the bare version"); The file / pins; Every other image / carries its digest (reworded: "is pinned by its digest"); a tag that is moved / cannot change; The file / starts these services; The API and the worker / share no mount; Run state / passes between them; the worker / needs no configuration mount; replacing the worker / loses nothing; The worker / keeps the adapter versions.
Licence: The object store / runs; Silo / is; It / is licensed; The deployment / does not publish; The Sync services / reach it; A team / can use.
Set values: Compose / provides defaults, requires; The optional admin API token / lets the CLI sign in; `config --quiet` / prints nothing, names; The defaults / suit a test deployment (reworded: "Use the defaults ... only on a test deployment"); you / set.
Start: `up -d --wait` / pulls, runs, returns; `--wait` / has no time limit; `--wait-timeout 420` / makes the command fail; `status` / must be; the worker / has sent; status / can read; an entry / names the cause; the troubleshooting link / gives the action; A healthy answer / confirms, does not check; The same address / serves the web interface.
First start: the bootstrap jobs / create; A second up / creates none twice; The bootstrap / registers nothing; the service / starts with no configuration; Whether a configuration is valid / is answered by `configs validate` (reworded: "To check a registered sync configuration, run `configs validate`"); sync-api and sync-worker / start only after; The last step / records; it / reads; It / stops with a line; The deployment / publishes one port, binds it, serves no UI; The same port / serves; the Prefect API ... / publish no port; External exposure and TLS termination / are not part.
Check who: The bundled CLI / presents the token (reworded: "sends"); The output / shows; The password / is the value.
Version: The response / shows.
Moving: Start; Do not point; Register; review; This release / has no in-place migration (reworded: "Infrahub Sync 3.0 has"); It / does not move.
Install the CLI: Run; The CLI / is published, needs Python; Install; The CLI / depends on the SDK; You / can run; A command / needs a file mounted; Run.
Connect: The CLI / reads; the token / is the value; The token / has no option, so it does not appear; Instead of a token, a person / can sign in; The CLI / saves, presents (reworded: "sends"); the CLI / presents the variable (reworded: "sends"); the CLI / checks, refuses; It / prints; A token / fails with an authentication error (reworded: "When the service does not accept the token, the command fails"); Wherever a command / takes CONFIG_ID; The CLI / tries; A name / belongs to one configuration.
Next steps: four imperative items with links.

Count: 214 sentences and items walked. Rewritten after the walk: 9 (publishes, "Tags carry", "carries its digest", "defaults suit", "whether a configuration is valid is answered", "This release has", "a token fails", "a switch starts", and "presents" in three places counted once).

## Verb walk

runs, installs, registers, compares, starts (a deployment), holds, publishes (an image: literal), pulls, fetch, pins (an image to a digest: container term), carries (replaced), share (a mount), passes between (run state: kept; the state is stored in PostgreSQL and the object store, which the sentence says), keeps, reads, binds (a port: networking term), serves, presents (replaced by "sends" three times), refuses, validate, converges (removed with the old section). 21 listed; 4 replaced.

## Naturalness read

Read continuously. Heading names describe the step. The Compose steps are ordered by their headings. No section opens with the word "use" except two section openers where "Use" is an instruction.
