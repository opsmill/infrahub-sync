"""Manual S/M/L benchmark cells against disposable NetBox and pinned Infrahub stacks."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

import structlog
import yaml
from invoke import Context, task
from rich.console import Console
from rich.table import Table

from development.bench.records import (
    ACTION_NAMES,
    ResultRecord,
    count_delta,
    expected_actions,
    mapped_kinds,
    medians,
    parse_v2_summary,
    stage_seconds,
    validate_result,
    validate_source_counts,
)
from development.bench.runtime import (
    LIMIT_SECONDS,
    BenchmarkError,
    MemorySampler,
    QuietContext,
    docker_memory_mib,
    machine_info,
    measured_process,
    output,
)
from development.bench.v2 import generation_command, release_environment, sync_command
from development.netbox.datasets.netbox_api import NetboxAPI
from development.netbox.datasets.tier_data import FOUNDATION_COUNTS, TIER_COUNTS, validate_tier
from infrahub_sync.client import (
    CancelRunRequest,
    ConfigMutationRequest,
    CreateRunRequest,
    RunWaitTimeoutError,
    SyncClient,
    SyncClientError,
)
from infrahub_sync.plan.digest import operations_digest

from . import dev, netbox

if TYPE_CHECKING:
    from datetime import datetime

    from infrahub_sync.client import OrchestrationSummary, PlanResource, PublicRunResource, RunResource

ROOT = netbox.REPO_ROOT
STATE = netbox.STATE_DIR / "bench"
RESULTS = netbox.STATE_DIR / "benchmarks" / "results.jsonl"
INFRAHUB_VERSION = "1.12.5"
INFRAHUB_IMAGE = "registry.opsmill.io/opsmill/infrahub"
# The outcome of a `sync` that completed and stopped for review of the records its plan
# leaves out (`infrahub_sync.service.flow.LEFT_OUT_STOP_OUTCOME`; the service extra is not
# imported here).
LEFT_OUT_STOP_OUTCOME = "left-out-review-required"
# Fixed outside any checkout: every runner mutates the same Docker projects.
# The pinned destination's Compose project, apart from the development stack's own.
DESTINATION_PROJECT = "infrahub-sync-benchmark"
RUNNER_LOCK = Path("/tmp/infrahub-sync-benchmark-infrahub-sync-dev-netbox.lock")  # noqa: S108 -- machine-wide lock
# Another address the host reaches the destination's published port at, such as a Docker
# host on another address. `--infrahub-url` wins. The port must stay the published one.
INFRAHUB_HOST_URL_VARIABLE = "INFRAHUB_SYNC_DEV_INFRAHUB_HOST_URL"
_DEFAULT_PORTS = {"http": 80, "https": 443}
log = structlog.get_logger()


def infrahub_host_url(publication: dev.Publication, option: str = "") -> str:
    """Return the URL the host reaches the benchmark destination's Infrahub at.

    `publication` is the host port the destination's own Compose configuration publishes
    for `infrahub-server` (`INFRAHUB_PORT`, default 8000). `--infrahub-url`, else
    `INFRAHUB_SYNC_DEV_INFRAHUB_HOST_URL`, replaces only the host name: Compose publishes
    the destination on that port whatever the URL says, so a URL naming another port would
    reach another Infrahub, or none.

    Raises:
        BenchmarkError: when the chosen URL has no host name or names another port.
    """
    chosen = (option or os.environ.get(INFRAHUB_HOST_URL_VARIABLE, "")).rstrip("/")
    if not chosen:
        return publication.url
    parts = urlsplit(chosen)
    try:
        port = parts.port or _DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        port = None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname or port is None:
        msg = f"--infrahub-url or {INFRAHUB_HOST_URL_VARIABLE} needs an http(s) URL with a host name"
        raise BenchmarkError(msg)
    if str(port) != publication.port:
        msg = (
            f"--infrahub-url or {INFRAHUB_HOST_URL_VARIABLE} names port {port}, but the benchmark destination"
            f" publishes infrahub-server on host port {publication.port}; use port {publication.port},"
            " or set INFRAHUB_PORT to publish the destination on another port"
        )
        raise BenchmarkError(msg)
    return chosen


def destination_infrahub(context: Context, target: dev.ComposeTarget) -> tuple[dev.Publication, str]:
    """Return the destination's `infrahub-server` host publication and initial admin token.

    Both come from the destination's own resolved Compose configuration, never from the
    development settings, which follow the Infrahub network selection.

    Raises:
        BenchmarkError: when Compose cannot resolve the destination, it publishes no Infrahub
            port, or it publishes Infrahub beyond loopback with the public development admin token.
    """
    try:
        resolved = dev.resolved_compose(context, target)
        publication, token = dev.infrahub_server(resolved.get("services") or {})
    except (dev.DevStackError, KeyError):
        msg = "cannot resolve the benchmark destination's infrahub-server publication from its Compose configuration"
        raise BenchmarkError(msg) from None
    try:
        dev.require_private_infrahub(publication, token)
    except dev.DevStackError as exc:
        raise BenchmarkError(str(exc)) from None
    return publication, token


def cell_options(  # noqa: PLR0913, PLR0917 -- cell coordinates
    line: str, tier: str, scenario: str, variant: str, repetitions: int, v2_ref: str
) -> None:
    """Validate all options before any destructive stack operation."""
    validate_tier(tier)
    if line not in {"v2", "v3"} or scenario not in {"cold", "warm", "changed"} or repetitions < 1:
        msg = "expected line v2/v3, scenario cold/warm/changed, and positive repetitions"
        raise ValueError(msg)
    variants = {"full"} if line == "v3" else {"full", "parallel", "incremental"}
    if variant not in variants or (variant == "incremental" and scenario != "changed"):
        msg = "incremental is only for v2 changed; v3 supports only full"
        raise ValueError(msg)
    if line == "v2" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", v2_ref):
        msg = "pass a named main release tag or commit with --v2-ref"
        raise ValueError(msg)
    if line == "v3" and not os.environ.get("INFRAHUB_SYNC_API_TOKEN"):
        msg = "set INFRAHUB_SYNC_API_TOKEN for the local development stack"
        raise ValueError(msg)
    netbox.verify_tier_dump(tier)


def write_options(line: str, write_batch_size: int, write_concurrency: int) -> dict[str, int]:
    """Return the destination write settings a v3 cell registers; an option of 0 is not given.

    Raises:
        ValueError: an option is below 0, or is given for the line v2, which has no such setting.
    """
    options = {"write_batch_size": write_batch_size, "write_concurrency": write_concurrency}
    if any(value < 0 for value in options.values()):
        msg = "--write-batch-size and --write-concurrency must be at least 1, or 0 to keep the sync configuration's default"
        raise ValueError(msg)
    given = {name: value for name, value in options.items() if value}
    if given and line != "v3":
        msg = "--write-batch-size and --write-concurrency apply only to the line v3"
        raise ValueError(msg)
    return given


class CellStack:
    """Manage only disposable benchmark stacks, with quiet legacy task calls."""

    def __init__(self, infrahub_url: str = "") -> None:
        self.context = QuietContext()
        self.netbox_env = netbox.load_netbox_env()
        # The destination is the development file's Infrahub services under their own
        # project, pinned to the benchmark's Infrahub image whatever the shell selects.
        self.destination_project = DESTINATION_PROJECT
        self.destination_env = {
            "VERSION": INFRAHUB_VERSION,
            "INFRAHUB_DOCKER_IMAGE": INFRAHUB_IMAGE,
            "INFRAHUB_DOCKER_IMAGE_DIGEST": "",
        }
        self.deadline = time.monotonic() + LIMIT_SECONDS
        self.context.deadline = self.deadline
        publication, self.infrahub_token = destination_infrahub(self.context, self.destination_target)
        self.infrahub_url = infrahub_host_url(publication, infrahub_url)
        self.worker = ""
        self.started_sync = False
        self.started_netbox = False
        self.started_destination = False

    def remaining(self) -> float:
        """Budget stack commands, schema load, baseline, changes, and sync; check after validation.

        Local file work is not interrupted; v2 setup and HTTP reads use their own timeouts.
        Cleanup replaces this deadline with a separate five-minute budget.
        """
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            msg = "cell exceeded the six-hour limit"
            raise TimeoutError(msg)
        return remaining

    def compose(self, arguments: str) -> None:
        """Run the development file's `infrahub` profile as the isolated pinned destination."""
        dev.compose(self.context, arguments, target=self.destination_target)

    @property
    def destination_target(self) -> dev.ComposeTarget:
        """The pinned destination: the development file's `infrahub` profile under its own project."""
        return dev.ComposeTarget(project=self.destination_project, profiles=("infrahub",), env=self.destination_env)

    def reset(self, tier: str) -> None:
        """Restore NetBox and recreate an empty pinned destination before each repetition."""
        self.require_exclusive_sync()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.started_netbox = True
            netbox.restore(self.context, tier=tier)
            self.started_destination = True
            self.compose("down --volumes --remove-orphans")
            services = yaml.safe_load(dev.INFRAHUB_COMPOSE_FILE.read_text(encoding="utf-8"))["services"]
            # Schema loading needs the Infrahub workers, which are not server dependencies.
            selected = " ".join(shlex.quote(name) for name in services)
            self.compose(f"up --detach --wait --wait-timeout {netbox.WAIT_TIMEOUT_SECONDS} {selected}")
        env = os.environ | {"INFRAHUB_ADDRESS": self.infrahub_url, "INFRAHUB_API_TOKEN": self.infrahub_token}
        output(
            [
                str(ROOT / ".venv/bin/infrahubctl"),
                "schema",
                "load",
                "--wait",
                "120",
                str(ROOT / "tests/data/nightly_schema/traditional-infrastructure-sot"),
            ],
            cwd=ROOT,
            env=env,
            timeout=self.remaining(),
        )

    def destination_identity(self) -> tuple[str, str, str | None]:
        """Verify the running server version and record its immutable Docker image identity."""
        import docker  # noqa: PLC0415 -- manual benchmark boundary
        from infrahub_sdk import InfrahubClientSync  # noqa: PLC0415

        client = InfrahubClientSync(address=self.infrahub_url, config={"api_token": self.infrahub_token})
        version = client.get_version()
        if version != INFRAHUB_VERSION:
            msg = "running Infrahub version differs from the benchmark pin"
            raise BenchmarkError(msg)
        with contextlib.closing(docker.from_env(timeout=5)) as engine:
            containers = engine.containers.list(
                filters={
                    "label": [
                        "com.docker.compose.project=" + self.destination_project,
                        "com.docker.compose.service=infrahub-server",
                    ]
                }
            )
            if len(containers) != 1:
                msg = "expected exactly one benchmark Infrahub server"
                raise BenchmarkError(msg)
            image = containers[0].image
            digest = next(
                (value for value in image.attrs.get("RepoDigests", []) if value.startswith(INFRAHUB_IMAGE + "@")), None
            )
            return version, image.id, digest

    def require_exclusive_sync(self) -> None:
        """Refuse a conflicting Compose selection or any development container before changing either database."""
        project = os.environ.get("COMPOSE_PROJECT_NAME")
        compose_file = os.environ.get("COMPOSE_FILE")
        if project and project != netbox.DEV_STACK_PROJECT:
            msg = "unset conflicting COMPOSE_PROJECT_NAME before benchmarking"
            raise BenchmarkError(msg)
        if compose_file and (ROOT / compose_file).resolve() != ROOT / dev.DEV_COMPOSE_FILE:
            msg = "unset conflicting COMPOSE_FILE before benchmarking"
            raise BenchmarkError(msg)
        # The existing dev task owns its fixed project. Refuse another caller's stack.
        if self.sync_containers():
            msg = "the development Sync stack has existing containers; run uv run invoke dev.destroy before benchmarking (removes volumes)"
            raise BenchmarkError(msg)

    def sync_containers(self) -> str:
        """Inspect the same project used by every Sync lifecycle command."""
        return self.context.run(
            f"docker ps --all --quiet --filter label=com.docker.compose.project={netbox.DEV_STACK_PROJECT}"
        ).stdout.strip()

    def start_sync(self) -> None:
        """Build the current checkout, start the existing API/worker tasks quietly, store the credentials.

        The shipped sync configuration names the stored credentials `netbox-token` and `infrahub-token`.
        Once the Sync API runs, both are stored through it with the tokens of the benchmark's
        NetBox and Infrahub. No Sync service is given either token in a variable.
        """
        self.require_exclusive_sync()
        netbox_token = netbox.netbox_token(self.netbox_env)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            dev._build(self.context, project=netbox.DEV_STACK_PROJECT)  # noqa: SLF001 -- pinned project is private to the runner
            try:
                dev._start(  # noqa: SLF001 -- pinned project is private to the runner
                    self.context, project=netbox.DEV_STACK_PROJECT, attach_infrahub=False
                )
            finally:
                # A failed up may still have created containers; a failed build owns none.
                deadline = self.context.deadline
                self.context.deadline = time.monotonic() + 5
                try:
                    self.started_sync = bool(self.sync_containers())
                finally:
                    self.context.deadline = deadline
        try:
            dev.store_development_credentials(
                dev.API_URL,
                os.environ.get("INFRAHUB_SYNC_API_TOKEN", ""),
                {dev.NETBOX_CREDENTIAL: netbox_token, dev.INFRAHUB_CREDENTIAL: self.infrahub_token},
            )
        except dev.DevStackError as exc:
            raise BenchmarkError(str(exc)) from exc
        workers = netbox.dev_worker_containers(self.context)
        if len(workers) != 1:
            msg = "expected exactly one benchmark worker"
            raise BenchmarkError(msg)
        self.worker = workers[0]
        self.context.run(
            f"docker network connect {shlex.quote(self.destination_project + '_default')} {shlex.quote(self.worker)}"
        )

    def sync_configuration(self, *, worker: bool) -> dict:
        """Copy the shipped sync configuration, replacing only local connection URLs."""
        destination = self.infrahub_url
        if worker:
            # Resolve the server's network alias from the existing Compose service name.
            services = yaml.safe_load(dev.INFRAHUB_COMPOSE_FILE.read_text(encoding="utf-8"))["services"]
            # The source file lists infrastructure ports too; choose the HTTP server by its healthcheck.
            server = next(
                name for name, service in services.items() if "api/config" in str(service.get("healthcheck", ""))
            )
            destination = netbox.SHIPPED_INFRAHUB_URL.replace("localhost", server)
        text = netbox.local_configuration_text(
            netbox.SHIPPED_CONFIGURATION.read_text(encoding="utf-8"),
            netbox.WORKER_NETBOX_URL if worker else netbox.netbox_url(self.netbox_env),
            destination,
        )
        return yaml.safe_load(text)

    def counts(self, mapping: dict[str, list[str]]) -> tuple[dict[str, int], dict[str, int]]:
        """Read all source endpoint totals and mapped destination kind totals."""
        from infrahub_sdk import InfrahubClientSync  # noqa: PLC0415 -- optional SDK boundary

        with NetboxAPI(netbox.netbox_url(self.netbox_env), netbox.netbox_token(self.netbox_env)) as api:
            source = {kind: api.count(kind) for kind in (*TIER_COUNTS["S"], *FOUNDATION_COUNTS)}
        client = InfrahubClientSync(address=self.infrahub_url, config={"api_token": self.infrahub_token})
        destination = {kind: client.count(kind=kind) for kinds in mapping.values() for kind in kinds}
        return source, destination

    def memory(self) -> float:
        """Read Docker stats without the two-cycle CPU wait, for one-second sampling."""
        import docker  # noqa: PLC0415 -- only manual v3 cells need the Docker SDK
        from docker.errors import DockerException  # noqa: PLC0415

        try:
            with contextlib.closing(docker.from_env(timeout=5)) as client:
                statistics = client.api.stats(self.worker, stream=False, one_shot=True)
            return docker_memory_mib(statistics)
        except (DockerException, KeyError, TypeError, ValueError):
            msg = "worker Docker stats sampling failed"
            raise BenchmarkError(msg) from None

    def close(self) -> None:
        """Remove stacks and volumes created by this cell, including the disposable source."""
        self.deadline = time.monotonic() + 300
        self.context.deadline = self.deadline
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                if self.started_sync:
                    dev._destroy(self.context, project=netbox.DEV_STACK_PROJECT)  # noqa: SLF001 -- pinned project
            finally:
                try:
                    if self.started_destination:
                        self.compose("down --volumes --remove-orphans")
                finally:
                    if self.started_netbox:
                        netbox.destroy(self.context)


def v2_environment(ref: str) -> tuple[Path, str, str]:
    """Build one isolated release worktree/environment and record its immutable identity."""
    import tomllib  # noqa: PLC0415 -- the tasks load without a TOML library (test_invoke_tasks_load_without_toml)

    output(["git", "fetch", "origin", "main", "--tags"], cwd=ROOT)
    commit = output(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=ROOT)
    output(["git", "merge-base", "--is-ancestor", commit, "origin/main"], cwd=ROOT)
    directory = STATE / f"v2-{ref}"
    if not directory.exists():
        output(["git", "worktree", "add", "--detach", str(directory), commit], cwd=ROOT)
    if output(["git", "rev-parse", "HEAD"], cwd=directory) != commit:
        msg = "cached v2 environment differs from the requested reference"
        raise BenchmarkError(msg)
    env = release_environment(directory)
    output(["uv", "sync", "--extra", "dev"], cwd=directory, env=env)
    output(
        ["uv", "pip", "install", "--python", str(directory / ".venv/bin/python"), "pynetbox>=7.6,<8"],
        cwd=directory,
        env=env,
    )
    version = tomllib.loads((directory / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    return directory, version, commit


def v2_inputs(stack: CellStack, directory: Path) -> tuple[Path, dict[str, str]]:
    """Write unchanged mapping entries and supply local credentials only in the environment."""
    config_dir = directory / ".benchmark-mapping"
    config_dir.mkdir(exist_ok=True)
    config = stack.sync_configuration(worker=False)["configuration"]
    # Only transport/credential settings are runtime-specific; mapping entries are copied unchanged.
    # The shipped sync configuration names a stored credential in each block; a v2 release has no such key.
    config["source"].pop("credential")
    config["destination"].pop("credential")
    (config_dir / "config.yml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    env = release_environment(directory) | {
        "NETBOX_TOKEN": netbox.netbox_token(stack.netbox_env),
        "NETBOX_ADDRESS": netbox.netbox_url(stack.netbox_env),
        "NETBOX_URL": netbox.netbox_url(stack.netbox_env),
        "INFRAHUB_API_TOKEN": stack.infrahub_token,
        "INFRAHUB_ADDRESS": stack.infrahub_url,
        "INFRAHUB_URL": stack.infrahub_url,
    }
    return config_dir, env


def prepare_v2(stack: CellStack, directory: Path) -> None:
    """Generate the release's adapters before timing, without adapting its mapping."""
    config_dir, env = v2_inputs(stack, directory)
    path = config_dir / "config.yml"
    original = path.read_text(encoding="utf-8")
    configuration = yaml.safe_load(original)
    # The legacy generate command reads its SDK credential only from settings.
    # Supply the environment credential privately for generation, then remove it.
    configuration["destination"]["settings"]["token"] = env["INFRAHUB_API_TOKEN"]
    path.chmod(0o600)
    try:
        path.write_text(yaml.safe_dump(configuration, sort_keys=False), encoding="utf-8")
        output(generation_command(directory, config_dir), cwd=directory, env=env, timeout=stack.remaining())
    except BenchmarkError:
        msg = "v2 adapter generation failed; the unchanged current mapping may be incompatible with this release"
        raise BenchmarkError(msg) from None
    finally:
        path.write_text(original, encoding="utf-8")


def v2_sync(stack: CellStack, directory: Path, variant: str, timeout: float) -> tuple[str, float, float]:
    """Run the unchanged mapping copy; compatibility failures are invalid benchmark cells."""
    config_dir, env = v2_inputs(stack, directory)
    argv = sync_command(directory, config_dir, variant)
    return measured_process(argv, directory, env, timeout)


def v3_sync(stack: CellStack, registered: tuple[str, int], record: ResultRecord, timeout: float) -> None:
    """Submit confirmed sync through the API, then verify plan and applied summaries."""

    with SyncClient(dev.API_URL, os.environ["INFRAHUB_SYNC_API_TOKEN"]) as client:
        started = time.monotonic()
        accepted = client.sync(
            CreateRunRequest(
                operation="sync",
                config_id=registered[0],
                registry_version=registered[1],
                confirm_writes=True,
                reason="manual benchmark cell",
            ),
            uuid4().hex,
        )
        record.run_id = accepted.run.run_id
        with MemorySampler(stack.memory) as sampler:
            try:
                finished = client.wait_for_run(
                    accepted, timeout=max(0.001, timeout - (time.monotonic() - started)), poll_interval=1
                )
                record.wall_seconds = time.monotonic() - started
            except RunWaitTimeoutError:
                record.peak_rss_mb = sampler.peak or None
                with contextlib.suppress(SyncClientError):
                    client.cancel_run(record.run_id, CancelRunRequest(reason="benchmark six-hour limit"), uuid4().hex)
                msg = "sync exceeded the six-hour cell limit"
                raise TimeoutError(msg) from None
        record.peak_rss_mb = sampler.result()
        plan = client.get_plan(record.run_id)
        applied_ran = record_plan_actions(client, record, finished.run, plan)
        checkpoint = next(ref for ref in finished.run.artifact_refs if ref.kind == "saved-plan-review")
        if finished.run.finished_at is None:
            msg = "finished run has no timestamp"
            raise BenchmarkError(msg)
        record.plan_seconds, record.apply_seconds = stage_seconds(
            finished.run.started_at, checkpoint.created_at, finished.run.finished_at
        )
        if not applied_ran:
            record.apply_seconds = None
        # The size of the public review document, not of the internal plan bundle (research R15).
        record.plan_bytes = checkpoint.size
        record.operations_digest = operations_digest(plan.operations)
        record_plan_step(record, reading_entry(finished))


def record_plan_actions(client: SyncClient, record: ResultRecord, run: PublicRunResource, plan: PlanResource) -> bool:
    """Check the saved plan against the scenario and the apply, record its actions, and say whether an apply ran."""
    summary = plan.summary
    # A plan with no change holds no operation at all, deletes included (FR-025, FR-030).
    if record.scenario == "warm" and summary.total:
        msg = f"warm plan holds {summary.total} operation(s); a plan with no change must be empty"
        raise BenchmarkError(msg)
    actions: dict[str, dict[str, int]] = {action: {} for action in ACTION_NAMES}
    for operation in plan.operations:
        bucket = actions[operation.action]
        bucket[operation.kind] = bucket.get(operation.kind, 0) + 1
    if sum(actions["delete"].values()) != summary.deletes_not_executed:
        msg = "plan's nonexecuted delete disclosure differs from its operations"
        raise BenchmarkError(msg)
    applied_ran = run.phase == "applied"
    if applied_ran:
        applied = client.get_results(run.run_id).results["summary"]
        if applied != {action: sum(counts.values()) for action, counts in actions.items()}:
            msg = "apply summary differs from the saved plan"
            raise BenchmarkError(msg)
        record.action_evidence = "run-plan-and-apply-summary"
    elif summary.left_out and run.phase == "planned" and run.outcome == LEFT_OUT_STOP_OUTCOME:
        # The sync completed and stopped at `planned` for review of the records left out:
        # nothing was written, and its results summary is the plan summary, not an apply
        # summary (FR-029). A run that failed or was cancelled has another outcome.
        actions["create"], actions["update"] = {}, {}
        record.action_evidence = "run-plan-left-out-stop"
    else:
        msg = (
            f"sync stopped before its apply in phase {run.phase} with outcome {run.outcome}, "
            "not as a completed stop for records left out"
        )
        raise BenchmarkError(msg)
    # The current apply summary counts saved operations, including undispatched deletes.
    # Use the plan's explicit disclosure to report only executed actions.
    record.skipped_deletes = dict(actions["delete"])
    actions["delete"] = {}
    record.actions = actions
    record.left_out, record.kept, record.problems = summary.left_out, summary.kept, summary.problems
    return applied_ran


def record_plan_step(record: ResultRecord, entry: OrchestrationSummary) -> None:
    """Record the seconds of each part of the plan step and the read mode of each side."""
    record.plan_parts = plan_parts(entry)
    reads = entry.reads
    record.source_read_mode = reads.source.read_mode if reads and reads.source else None
    record.destination_read_mode = reads.destination.read_mode if reads and reads.destination else None


def reading_entry(resource: RunResource) -> OrchestrationSummary:
    """The latest execution of the run that read both sides and built the plan."""
    entry = next((entry for entry in reversed(resource.orchestration) if entry.purpose in {"plan", "sync"}), None)
    if entry is None:
        msg = "run response holds no plan or sync execution"
        raise BenchmarkError(msg)
    return entry


def plan_parts(entry: OrchestrationSummary) -> dict[str, float]:
    """Seconds per part of the plan step, both reads included; a part without both times is left out."""
    spans: dict[str, tuple[datetime | None, datetime | None]] = {}
    if entry.plan_step is not None:
        spans.update({name: (part.started_at, part.ended_at) for name, part in entry.plan_step.parts.items()})
    if entry.reads is not None:
        for name, side in (("source_read", entry.reads.source), ("destination_read", entry.reads.destination)):
            if side is not None:
                spans[name] = (side.started_at, side.ended_at)
    return {
        name: (ended - started).total_seconds()
        for name, (started, ended) in spans.items()
        if started is not None and ended is not None
    }


@task(
    name="run",
    help={
        "infrahub-url": (
            f"The benchmark destination's URL from the host; default {INFRAHUB_HOST_URL_VARIABLE}, else"
            " the address the destination publishes. Changes only the host; the port must match"
        ),
        "write-batch-size": (
            "v3 only: the destination setting write_batch_size of the registered sync configuration; 0 keeps the default"
        ),
        "write-concurrency": (
            "v3 only: the destination setting write_concurrency of the registered sync configuration; 0 keeps the default"
        ),
    },
)
def run_cell(  # noqa: PLR0913, PLR0917, PLR0912, PLR0914, PLR0915 -- one record per repetition
    _context: Context,
    line: str = "v3",
    tier: str = "S",
    scenario: str = "cold",
    variant: str = "full",
    repetitions: int = 1,
    v2_ref: str = "",
    infrahub_url: str = "",
    write_batch_size: int = 0,
    write_concurrency: int = 0,
) -> None:
    """Run a destructive, manual cell, restoring both databases for every repetition."""
    import tomllib  # noqa: PLC0415 -- the tasks load without a TOML library (test_invoke_tasks_load_without_toml)

    cell_options(line, tier, scenario, variant, repetitions, v2_ref)
    write_settings = write_options(line, write_batch_size, write_concurrency)
    STATE.mkdir(parents=True, exist_ok=True)
    import fcntl  # noqa: PLC0415 -- Linux benchmark host

    try:
        descriptor = os.open(RUNNER_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    except OSError:
        msg = (
            f"cannot open {RUNNER_LOCK}: it is a symbolic link, or another user created it without write access for you"
        )
        raise BenchmarkError(msg) from None
    lock_file = os.fdopen(descriptor, "a", encoding="utf-8")
    with lock_file as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            msg = "another benchmark cell is running"
            raise BenchmarkError(msg) from None
        directory, version, commit = (
            ROOT,
            tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"],
            output(["git", "rev-parse", "HEAD"], cwd=ROOT)
            + ("-dirty" if output(["git", "status", "--porcelain"], cwd=ROOT) else ""),
        )
        harness_commit = commit
        configuration = yaml.safe_load(netbox.SHIPPED_CONFIGURATION.read_text(encoding="utf-8"))["configuration"]
        mapping_sha256 = hashlib.sha256(
            json.dumps(configuration["schema_mapping"], sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        for repetition in range(1, repetitions + 1):
            record = ResultRecord(
                line,
                v2_ref if line == "v2" else version,
                harness_commit,
                tier,
                scenario,
                variant,
                repetition,
                machine=machine_info(),
                harness_commit=harness_commit,
                mapping_sha256=mapping_sha256,
                write_batch_size=write_settings.get("write_batch_size"),
                write_concurrency=write_settings.get("write_concurrency"),
            )
            stack = CellStack(infrahub_url=infrahub_url)
            mapping = None
            try:
                if line == "v2":
                    directory, version, release_commit = v2_environment(v2_ref)
                    record.version, record.commit = version + " (" + v2_ref + ")", release_commit
                    shutil.rmtree(directory / ".infrahub-sync-cache" / "from-netbox", ignore_errors=True)
                stack.reset(tier)
                record.infrahub_version, record.infrahub_image_id, record.infrahub_image_digest = (
                    stack.destination_identity()
                )
                mapping = mapped_kinds(stack.sync_configuration(worker=False)["configuration"])
                if line == "v2":
                    prepare_v2(stack, directory)
                registered = ("", 0)
                if line == "v3":
                    stack.start_sync()
                    # The sync configuration's source adapter has no registered version until it is installed.
                    dev.install_demo_adapter(
                        dev.API_URL,
                        os.environ["INFRAHUB_SYNC_API_TOKEN"],
                        os.environ.get(dev.DEMO_ADAPTER_TOKEN_VARIABLE) or None,
                    )
                    configuration = stack.sync_configuration(worker=True)
                    if write_settings:
                        destination = configuration["configuration"]["destination"]
                        destination["settings"] = {**(destination.get("settings") or {}), **write_settings}
                    with SyncClient(dev.API_URL, os.environ["INFRAHUB_SYNC_API_TOKEN"]) as client:
                        resource = client.register_config(
                            ConfigMutationRequest(
                                configuration=configuration,
                                reason="manual benchmark sync configuration",
                            ),
                            uuid4().hex,
                        )
                        registered = resource.configuration.config_id, resource.version.registry_version
                if scenario != "cold":
                    if line == "v3":
                        baseline = ResultRecord(line, version, commit, tier, "cold", "full", repetition)
                        v3_sync(stack, registered, baseline, stack.remaining())
                    else:
                        v2_sync(stack, directory, "full" if variant == "incremental" else variant, stack.remaining())
                    source, counts = stack.counts(mapping)
                    validate_source_counts(tier, source)
                    validate_result(tier, "cold", counts, {}, mapping)
                expected = None
                change_document = None
                if scenario == "changed":
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        netbox.change(stack.context, tier=tier)
                    change_document = json.loads(
                        (netbox.STATE_DIR / "changes" / f"{tier}.expected.json").read_text(encoding="utf-8")
                    )
                    expected = expected_actions(change_document, mapping)
                _, before = stack.counts(mapping)
                if line == "v3":
                    v3_sync(stack, registered, record, stack.remaining())
                else:
                    text, record.wall_seconds, record.peak_rss_mb = v2_sync(
                        stack, directory, variant, stack.remaining()
                    )
                    record.actions = parse_v2_summary(text, set(before)) or {}
                    record.action_evidence = "printed-summary" if record.actions else "count-delta"
                record.netbox_counts, record.infrahub_counts = stack.counts(mapping)
                if line == "v2" and not record.actions:
                    record.actions = count_delta(before, record.infrahub_counts)
                    if scenario in {"warm", "changed"}:
                        msg = "v2 summary unavailable: count deltas cannot prove updates or zero warm actions"
                        raise BenchmarkError(msg)  # noqa: TRY301 -- fail this cell before recording a time
                stack.remaining()
                validate_source_counts(tier, record.netbox_counts, change_document)
                validate_result(
                    tier,
                    scenario,
                    record.infrahub_counts,
                    record.actions,
                    mapping,
                    expected,
                    skipped_deletes=record.skipped_deletes if line == "v3" else None,
                )
                stack.remaining()
                record.status = "ok"
            except KeyboardInterrupt:
                record.error = "benchmark repetition interrupted by the user"
                raise
            except (TimeoutError, RunWaitTimeoutError):
                try:
                    stack.remaining()
                except TimeoutError:
                    record.status, record.error = "timed_out", "cell exceeded its time limit"
                else:
                    record.error = (
                        "benchmark command timed out before the six-hour cell limit; provider output suppressed"
                    )
            except Exception as exc:  # noqa: BLE001 -- suppress all provider causes at the result/output boundary
                if isinstance(exc, BenchmarkError):
                    try:
                        stack.remaining()
                    except TimeoutError:
                        record.status, record.error = "timed_out", "cell exceeded its time limit"
                record.error = record.error or (
                    str(exc)
                    if isinstance(exc, BenchmarkError)
                    else "cell failed during setup, sync, measurement, or validation; provider output suppressed"
                )
            finally:
                if mapping is not None and not record.infrahub_counts:
                    # Failed cells retain available count evidence; failure still clears all times.
                    with contextlib.suppress(Exception):
                        record.netbox_counts, record.infrahub_counts = stack.counts(mapping)
                try:
                    stack.close()
                except (BenchmarkError, TimeoutError):
                    if record.status != "timed_out":
                        record.status = "failed"
                    cleanup_error = "benchmark stack cleanup failed; remove the disposable stacks manually"
                    record.error = f"{record.error}; {cleanup_error}" if record.error else cleanup_error
                record.append(RESULTS)
            log.info(
                "benchmark_cell",
                line=line,
                tier=tier,
                scenario=scenario,
                variant=variant,
                repetition=repetition,
                status=record.status,
                error=record.error,
            )


def _write_setting_cell(row: dict[str, Any], key: str) -> str:
    """The write setting of a row's v3 run: empty without a v3 run, `default` when the run left it unset."""
    if row["v3_version"] is None:
        return ""
    return "default" if row[key] is None else str(row[key])


@task
def report(_context: Context) -> None:
    """Print medians of valid samples only, with separate line/version identities."""
    table = Table(title="Valid benchmark medians (seconds)")
    for label in (
        "Tier",
        "Scenario",
        "Harness commit",
        "Mapping SHA256",
        "Infrahub image ID",
        "Infrahub image digest",
        "v2 variant",
        "v2 version/commit",
        "v2 seconds",
        "v3 version/commit",
        "v3 write batch size",
        "v3 write concurrency",
        "v3 seconds",
    ):
        table.add_column(label)
    for row in medians(RESULTS):
        table.add_row(
            row["tier"],
            row["scenario"],
            row["harness_commit"] or "unknown",
            row["mapping_sha256"] or "unknown",
            row["infrahub_image_id"] or "unknown",
            row["infrahub_image_digest"] or "unknown",
            row["variant"],
            row["v2_version"] or "",
            f"{row['v2_seconds']:.3f}" if row["v2_seconds"] is not None else "",
            row["v3_version"] or "",
            _write_setting_cell(row, "v3_write_batch_size"),
            _write_setting_cell(row, "v3_write_concurrency"),
            f"{row['v3_seconds']:.3f}" if row["v3_seconds"] is not None else "",
        )
    Console().print(table)
    Console().print("Delete semantics: v2 executes deletes; v3 records deletes without executing them.")
