# Outline: Container image (`docs/docs/deploy/install/container-image.mdx`)

Plan entry: plan.txt line 2755. Page type: reference. Kind of work: rewrite of an existing page (235 lines before).
Gate summaries (the user is not available; each gate is recorded here and the work continues):

- Step 0 triage: rewrite, reference page, no new files, no moves to other pages.
- Step 2 audit: the old page is accurate against the code at the branch head (`development/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci-docker-image.yml`). Its faults are structure and length, not facts. It starts with the build, the registry sign-in is already removed, and it mixes the image reference with the Prefect security model and a Compose procedure.
- Step 2.5 and 2.7: the plan entry is the approved structure. Sources are the code, the plan entry and the old page. No Notion access.

## Reader and situation

- Reader: the person who installs Infrahub Sync, or who must have the image approved before it runs in their network. They look up a tag, a platform or a path.
- Reader question: which image do I pull, what does it write to, and how do I check that OpsMill built it?
- Situation (plan, marked as recommended by Claude): a team that runs containers under a security policy pins a version, runs the image with a read-only file system, and gives its security team a signature and a list of the software in the image.

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Opening | One image carries the Sync API, the worker, the start-up jobs, the CLI and Python. One approval covers every part. | Dockerfile CMD and ENTRYPOINT; docker-compose.yml |
| 2 | Pull the image | Registry path, tag table (version tag never moves, `latest` follows the newest stable release), pull without signing in. How a release builds, tests, tags and signs. | ci-docker-image.yml lines 7-8; old page |
| 3 | Supported platforms (anchor kept) | `linux/amd64` and `linux/arm64` in one tag. Link to the tested platforms. | ci-docker-image.yml; platforms-and-limits.mdx |
| 4 | Choose an image on Docker Compose (anchor kept) | `VERSION`, `INFRAHUB_SYNC_DOCKER_IMAGE`, `docker compose up -d --wait`. A pull error names the image. | docker-compose.yml line 185 |
| 5 | Start each part | Table of commands. The Kubernetes note: a `command` replaces the entrypoint. | Dockerfile lines 189-195; docker-compose.yml lines 244, 353 |
| 6 | Writable paths | User 10001:10001, read-only root, three mounts, ownership. One `docker run` example. | Dockerfile ENV lines; old page |
| 7 | Prefect API authentication (anchor kept) | Short: the Prefect server requires `INFRAHUB_SYNC_PREFECT_AUTH_STRING`; the worker starts only its own deployment. | old page lines 89-108; kept because configure.mdx and logs.mdx link to it |
| 8 | Adapters | The image holds the Infrahub adapter, git and uv. Other adapters install from an adapter source, for the maintained ones tags `<adapter>/v<version>` of `opsmill/infrahub-sync-adapters`. | old page; adapters.mdx |
| 9 | Labels | Three labels, one inspect command. | Dockerfile lines 136-141 |
| 10 | Verify | cosign verify and verify-attestation, SPDX and CycloneDX. | ci-docker-image.yml; old page |

Left out and where it goes: building the image locally (the contributor documentation, plan line 2797).

## Open points

- The Infrahub adapter in the image: when it moves to `opsmill/infrahub-sync-adapters` is not known (TODO kept in the page).
