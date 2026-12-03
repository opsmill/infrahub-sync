# One Infrahub Sync image for the Sync API, the service worker, deployment
# bootstrap, and one-off CLI or Python commands.
#
# Every external base carries its digest. The tag beside a digest is there for a
# human reader; the digest is the only authority, so a re-pointed tag cannot
# change what a rebuild of a recorded revision produces.

FROM python:3.13-slim-bookworm@sha256:ed86c82274b3c69b52fb5820f358f0bd7df0b603332063cb5c6e32bd220c3e6e AS base

# The pinned base predates Debian's fixes for CVE-2026-86145 (libpcre2-8-0) and
# CVE-2026-75803, CVE-2026-63072, CVE-2026-63076, CVE-2026-54874 (libssl3,
# openssl), and for ten perl-base findings (CVE-2026-12087, CVE-2026-13221,
# CVE-2026-42496, CVE-2026-57433, CVE-2026-8376, CVE-2026-42497,
# CVE-2026-48959, CVE-2026-48962, CVE-2026-57432, CVE-2026-7017). Pin the
# fixed packages too, so rebuilds cannot silently fall back to the vulnerable
# releases.
#
# The base's own pip is removed as well. uv builds the venv and the venv does not
# see the system site-packages, so nothing in this image can run that pip, yet its
# vendored copies (setuptools, msgpack, urllib3) are what image scanners report.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends \
    libpcre2-8-0=10.42-1+deb12u2 \
    libssl3=3.0.22-1~deb12u2 \
    openssl=3.0.22-1~deb12u2 \
    perl-base=5.36.0-7+deb12u4 \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall --yes --no-cache-dir pip \
 && rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13

# ---------------------------------------------------------------------------
# The uv program, at one fixed version. The build stage installs the committed
# lock with it, and the runtime stage carries the same program (FR-079). Both
# copy it from this one stage, so the two cannot differ.
# ---------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:0.9.7@sha256:ba4857bf2a068e9bc0e64eed8563b065908a4cd6bfb66b531a9c424c8e25e142 AS uv

# ---------------------------------------------------------------------------
# Build stage: install the committed lock.
# The third-party libraries of Sync come from `uv.lock`. The build backend that
# builds the Sync wheel, `hatchling`, is not in that lock: `[build-system]` of
# `pyproject.toml` names it with no version, so uv takes the newest release.
# ---------------------------------------------------------------------------
FROM base AS build

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/infrahub-sync/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE.txt ./

# Third-party dependencies come from the committed lock and change only when that
# lock does, so they install from their own layer against the shared uv cache.
#
# The project depends on a bare `infrahub-sdk`, and only the `dev` extra takes
# `infrahub-sdk[ctl]`, so neither `infrahubctl` nor a test framework reaches this
# profile and nothing has to be excluded from it. `tests/image/` holds that to the
# built image.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --extra service

COPY infrahub_sync ./infrahub_sync
COPY opsmill_prefect_extras ./opsmill_prefect_extras
# The NetBox demo's destination schema and configuration package. `pyproject.toml`
# force-includes them into the wheel under `infrahub_sync/demo/assets/`, so they keep
# their repository paths here and the wheel build below fails if either is missing.
COPY examples/netbox_to_infrahub/package.yml ./examples/netbox_to_infrahub/package.yml
COPY tests/data/nightly_schema/traditional-infrastructure-sot ./tests/data/nightly_schema/traditional-infrastructure-sot

# One local distribution carries both import trees above. uv keys a built wheel of
# a local distribution on metadata it can read without walking the tree, so a cache
# hit after a Python-only edit installs the earlier source while this image's
# recorded revision advances. Refreshing and reinstalling that one package builds
# its wheel from the source copied above; every dependency still comes from cache.
#
# `--no-editable` installs the project as a built distribution, so the runtime
# resolves `infrahub_sync` — and the worker's managed flow — by installed dotted
# identity rather than from a source tree the image would then have to carry.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --extra service \
        --refresh-package infrahub-sync --reinstall-package infrahub-sync

# ---------------------------------------------------------------------------
# Adapter files stage: build one adapter file for each adapter project under
# `adapters/`, for the processor type of the image.
# ---------------------------------------------------------------------------
# This stage starts from the build stage, because the build of an adapter file needs
# the installed Sync: its version, the list of the libraries it provides, and the
# interpreter of the build process. The step runs the one build code of a worker
# (FR-081, `infrahub_sync/adapter_files/build.py`): no code of a project runs. For
# each project it reads `pyproject.toml`, `uv.lock` and the declaration as data, and
# `uv` installs the wheels of the lock, each checked against the SHA-256 that the lock
# records, with no build backend; then a new Python process with an empty environment
# and no network copies the libraries and the package of the adapter into the file.
# The libraries that Sync provides are not carried. The download step uses a cache of
# its own in a temporary directory, so no cache of this stage or of the build stage
# is read or written.
#
# The step reads two package indexes, and chooses no version there: the public
# Python Package Index, and the isolation index of `urllib3-future` as an additional
# index (FR-082), from which the lock of `ipfabricsync` takes that library. A project
# cannot name an index.
#
# The stage builds the files for the processor type of the image that it is part
# of (`TARGETARCH`), so the image of each processor type carries the files of that
# processor type; a start refuses a file of another processor type. The download
# step installs the wheels for that target, so the stage gives the same files when
# it runs on another processor type.
#
# A change to an adapter project builds this stage again and no layer of the build
# stage, while a change to Sync builds the install of the build stage and this stage.
#
# `-P` keeps `/src` off the import path, so the module that runs is the one of the
# installed package, not the one of the source tree copied above. With no project
# under `adapters/` the directory is created empty and the list is empty. The files
# are made read-only here, and the runtime stage copies their modes. The directory
# is owned by root there, so the runtime user cannot add a file to it.
#
# The module writes the list of the files, `image_adapters.json` (the name, the
# version and the SHA-256 of each file), to `/opt/infrahub-sync/image_adapters.json`,
# outside the Sync package and outside the directory of the files. The runtime stage
# copies it there only: a start reads that one list in every image, the development
# stack included, and installs or adds a file of `/opt/infrahub-sync/adapters/` only
# when the list holds its SHA-256. No setting changes where the list is read.
FROM build AS adapter-files

ARG TARGETARCH
COPY adapters ./adapters
RUN case "${TARGETARCH}" in \
        amd64) platform=linux_x86_64 ;; \
        arm64) platform=linux_aarch64 ;; \
        *) echo "the image has no adapter files for the processor type '${TARGETARCH}'" >&2; exit 1 ;; \
    esac \
 && /opt/infrahub-sync/venv/bin/python -P -m infrahub_sync.adapter_files.image \
        /src/adapters /opt/infrahub-sync/adapters --list /opt/infrahub-sync/image_adapters.json \
        --platform "${platform}" \
        --additional-index https://jawah.github.io/urllib3.future/isolation/simple/ \
 && find /opt/infrahub-sync/adapters -type f -exec chmod 0444 {} + \
 && chmod 0444 /opt/infrahub-sync/image_adapters.json

# ---------------------------------------------------------------------------
# Web stage: build the web interface; no Node runtime reaches the runtime image.
# ---------------------------------------------------------------------------
# node:22-bookworm-slim matches the Node series of the frontend CI job. As above,
# the tag is for the reader and the digest is the authority.
FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS web

WORKDIR /src/frontend

# Corepack installs the pnpm release that `packageManager` in package.json names.
RUN corepack enable

# The install reads only the manifests, so it is copied first: a change to the
# sources then reuses the installed dependencies instead of installing them again.
COPY frontend/.npmrc frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
# The `[d]` wildcard lets the copy match nothing when the submodule was not
# fetched, so the guard below can name the cause instead of the COPY failing
# with a bare "not found".
COPY fronten[d]/vendor/infrahub/frontend/packages/ui/package.json ./vendor/infrahub/frontend/packages/ui/

# Without the submodule, `pnpm install --frozen-lockfile` still succeeds and the
# build fails later in `vite build` with an error that does not name the cause.
RUN test -f vendor/infrahub/frontend/packages/ui/package.json || { echo "frontend/vendor/infrahub is missing: run git submodule update --init frontend/vendor/infrahub" >&2; exit 1; }

RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile

COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json frontend/tsr.config.json ./
COPY frontend/src ./src
# Only the design system package of the opsmill/infrahub submodule; the rest of
# the submodule is not part of the build.
COPY fronten[d]/vendor/infrahub/frontend/packages/ui ./vendor/infrahub/frontend/packages/ui

RUN pnpm build

# ---------------------------------------------------------------------------
# Runtime stage
# ---------------------------------------------------------------------------
FROM base AS runtime

ARG VERSION
ARG REVISION
ARG CREATED
# The SHA-256 of `development/Dockerfile`, `pyproject.toml`, `uv.lock`, the web interface's
# build inputs under `frontend/` and the adapter projects under `adapters/`, set
# only by the development build. The
# development tasks compare it with the checkout to decide whether the image
# needs a rebuild. Release builds leave it empty.
ARG BUILD_INPUTS=""

LABEL org.opsmill.infrahub-sync.build-inputs="${BUILD_INPUTS}" \
      org.opencontainers.image.title="infrahub-sync" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.source="https://github.com/opsmill/infrahub-sync" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.created="${CREATED}"

# The three directories below are the only paths any command in this image
# writes to, so a deployment can mount them and leave the root filesystem
# read-only. Everything else — the interpreter, the installed distribution, and
# the recorded lock — stays owned by root and unwritable by the runtime user.
RUN groupadd --system --gid 10001 infrahub-sync \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /var/lib/infrahub-sync infrahub-sync \
 && install -d -o 10001 -g 10001 -m 0755 \
      /var/lib/infrahub-sync \
      /var/lib/infrahub-sync/prefect \
      /tmp/infrahub-sync

# tini is the first process (PID 1) of every container started from this image.
# The kernel delivers no signal to PID 1 that has no handler, and PID 1 must
# collect the exit status of orphaned processes. tini does both: it passes
# SIGTERM on to the command (`-g`: to its whole process group, so the child
# process of each run receives it too) and removes finished orphans. Same
# entrypoint as the Infrahub image.
#
# The runtime image also holds the `git` and `uv` programs, each at a fixed
# version (FR-079). Sync calls the programs; it depends on no Git library in
# Python. The Debian release of `git` is pinned here, and `uv` comes from the
# `uv` stage above, pinned by its digest.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends \
    tini=0.19.0-1+b3 \
    git=1:2.39.5-0+deb12u3 \
 && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

# The venv as the build stage installed it; the adapter files stage does not reach it.
COPY --from=build --chown=0:0 /opt/infrahub-sync/venv /opt/infrahub-sync/venv
# The adapter files that bootstrap registers, owned by root and read-only.
COPY --from=adapter-files --chown=0:0 /opt/infrahub-sync/adapters /opt/infrahub-sync/adapters
# The list of their checksums, the one list that a start reads (see the adapter files stage).
COPY --from=adapter-files --chown=0:0 /opt/infrahub-sync/image_adapters.json /opt/infrahub-sync/image_adapters.json
COPY --chown=0:0 pyproject.toml uv.lock /opt/infrahub-sync/
# The built web interface, served by the Sync API at the root.
COPY --from=web --chown=0:0 /src/frontend/dist /opt/infrahub-sync/web

ENV PATH=/opt/infrahub-sync/venv/bin:$PATH \
    HOME=/var/lib/infrahub-sync \
    PREFECT_HOME=/var/lib/infrahub-sync/prefect \
    TMPDIR=/tmp/infrahub-sync \
    INFRAHUB_SYNC_WEB_DIRECTORY=/opt/infrahub-sync/web

USER 10001:10001
WORKDIR /var/lib/infrahub-sync

# The API is the default because it is the safe one: it admits nothing until it
# is configured. The worker, the bootstrap, the CLI, and Python are explicit
# command overrides, which is why this image needs no shell dispatcher. A Compose
# `command:` keeps this entrypoint. A Kubernetes `command:` replaces it, so the
# Helm chart starts each command with `/usr/bin/tini -g --` itself.
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["python", "-m", "infrahub_sync.service.serve"]
