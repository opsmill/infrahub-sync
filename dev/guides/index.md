---
title: "Developer guides"
---

## Developer guides

Step-by-step procedures for adapter development, local service development, and release
qualification. For coding and testing rules, see [Guidelines](../guidelines/index.md); for
how the system works, see [Knowledge](../knowledge/index.md).

### Adapters

- [Adding an adapter](adding-an-adapter.md) — the procedure for adding a maintained source
  adapter to `opsmill/infrahub-sync-adapters`: the project under `adapters/`, its declaration, its tests, its
  install from Git and a plan in a development deployment.
- [Testing an adapter](testing-an-adapter.md) — how to write and run an adapter's unit and
  integration tests.
- [Write an adapter](../../docs/docs/integrations/authoring-adapters.mdx) — the public guide for an author outside
  OpsMill: the files of an adapter project, the build from a source, the install, and what a build
  refuses.

### The development environment

- [Local development stack](../../docs/docs/development-stack.mdx) — building the Sync image from your
  checkout, starting it in containers, and running a first sync against a local NetBox.
- [NetBox benchmark tiers](netbox-benchmark-tiers.md) — seeding, dumping, restoring, and changing
  the S, M, and L NetBox tiers.
- [Run a NetBox benchmark cell](netbox-benchmark-runner.md) — comparing v2 and v3 syncs
  and reading validated result records.
- [Capture web interface screenshots](capture-ui-screenshots.md) — check and regenerate the
  illustrative UI images in the user guide with a local Playwright browser.

### Releases

- [Publishing an image by hand](publishing-an-image.md) — when and how to dispatch the image
  workflow for a chosen commit and tags, how to verify the pushed image, and why a dispatch
  leaves `latest` alone.

### Related

- [Knowledge](../knowledge/index.md) — how the sync engine, service, and adapters work.
- [Repository tour](../knowledge/repository-tour.md) — where to find the code for each part of the system.
- [Guidelines](../guidelines/index.md) — adapter rules, repository-wide testing, and secret redaction.
- [Testing tiers](../guidelines/testing-tiers.md) — which test command to run after a step.
- [Constitution](../constitution.md) — the principles these guides serve.
