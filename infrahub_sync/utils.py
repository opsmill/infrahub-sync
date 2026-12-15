from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Union, cast

import structlog
from diffsync.store.local import LocalStore

from infrahub_sync.cache.paths import generate_run_id
from infrahub_sync.cache.paths import run_dir as stored_run_dir
from infrahub_sync.configuration.runtime import destination_branch
from infrahub_sync.configuration.storage import UnsupportedSyncStoreError
from infrahub_sync.generator import render_template
from infrahub_sync.generic_peers import generic_peers_for_destination as _generic_peers_for_order
from infrahub_sync.plan.errors import PlanVerificationError
from infrahub_sync.plan.models import ordered_checks
from infrahub_sync.plan.reader import read_plan_artifact_bytes
from infrahub_sync.plan.verify import destination_binding_failure, manifest_mapping_or_none
from infrahub_sync.plugin_loader import PluginLoader, PluginLoadError
from infrahub_sync.potenda import PlanCheck, Potenda
from infrahub_sync.runtime_schema import RuntimeModelScopeError, bind_runtime_models

logger = structlog.get_logger(__name__)

if TYPE_CHECKING:
    from collections.abc import MutableMapping

    from diffsync import Adapter
    from infrahub_sdk.schema import GenericSchema, NodeSchema

    from infrahub_sync import SyncAdapter, SyncInstance
    from infrahub_sync.plan.models import ApplyRecord
    from infrahub_sync.plan.ownership import WriteOwnership
    from infrahub_sync.plan.reader import RawPlanArtifact
    from infrahub_sync.potenda.apply_progress import ApplyProgressObserver
    from infrahub_sync.runtime_schema import RuntimeModelPlan


def render_adapter(
    sync_instance: SyncInstance,
    schema: MutableMapping[str, Union[NodeSchema, GenericSchema]],
) -> list[tuple[str, str]]:
    files_to_render = (
        ("diffsync_models.j2", "sync_models.py"),
        ("diffsync_adapter.j2", "sync_adapter.py"),
    )
    rendered_files = []
    for adapter_index, adapter in enumerate([sync_instance.source, sync_instance.destination]):
        output_dir_path = Path(sync_instance.directory, adapter.name)
        if not output_dir_path.is_dir():
            output_dir_path.mkdir(exist_ok=True)

        init_file_path = output_dir_path / "__init__.py"
        if not init_file_path.exists():
            init_file_path.touch()

        for item in files_to_render:
            render_template(
                template_file=Path(item[0]),
                output_dir=output_dir_path,
                output_file=Path(item[1]),
                context={"schema": schema, "adapter": adapter, "config": sync_instance},
                warn_optional_identifiers=adapter_index == 0,
            )
            output_file_path = output_dir_path / item[1]
            rendered_files.append((item[0], output_file_path))

    return rendered_files


def import_adapter(sync_instance: SyncInstance, adapter: SyncAdapter):
    # ALWAYS try the generated adapter class first
    if adapter.name and sync_instance.directory:
        directory = Path(sync_instance.directory)
        adapter_file_path = directory / f"{adapter.name}" / "sync_adapter.py"
        adapter_name = f"{PluginLoader().camelize(adapter.name)}Sync"

        if adapter_file_path.exists():
            # Add directory to path so relative imports work
            if str(directory) not in sys.path:
                sys.path.insert(0, str(directory))

            try:
                # Import the generated adapter module
                spec = importlib.util.spec_from_file_location(f"{adapter.name}.adapter", str(adapter_file_path))
                if spec is not None and spec.loader is not None:
                    adapter_module = importlib.util.module_from_spec(spec)
                    sys.modules[f"{adapter.name}.adapter"] = adapter_module
                    spec.loader.exec_module(adapter_module)

                    # Get the generated adapter class
                    generated_class = getattr(adapter_module, adapter_name, None)
                    if generated_class:
                        return generated_class
            except (ImportError, AttributeError, SyntaxError, TypeError, ValueError, OSError) as exc:
                logger.warning("Could not load generated adapter from %s: %s", adapter_file_path, exc)

    # Fall back to the general loader. The "sync" classes could be declared into a
    # separate module, and this local path keeps the adapter-path, environment and
    # filesystem resolution it has always had; only registered admission is narrowed.
    loader = PluginLoader.from_env_and_args(adapter_paths=sync_instance.adapters_path or [])
    try:
        return loader.resolve(adapter.adapter or adapter.name)
    except PluginLoadError as exc:
        if adapter.adapter:
            msg = f"Failed to load adapter '{adapter.adapter}': {exc}"
            raise ImportError(msg) from exc
        return None


def _adapter_classes(
    sync_instance: SyncInstance, runtime_models: RuntimeModelPlan | None
) -> tuple[type[Any], type[Any]]:
    """Resolve both sides' adapter classes for one run.

    A registered run took them from its runtime model plan: the source classes of its
    adapter file, or the Infrahub classes of the Sync package. Nothing here reads the
    configuration directory for it. A run with no runtime model plan keeps the
    generated-wrapper-first resolution of :func:`import_adapter`. No route of a deployment
    starts such a run: the direct Prefect flow, which did, is retired, and what remains is a
    run that a test or a development script builds without the Sync API.

    Raises:
        ImportError: either side's adapter class could not be loaded.
    """
    if runtime_models is not None:
        if runtime_models.source is None:
            msg = "engine assembly needs both adapters, but this run prepared a destination-only runtime model plan"
            raise RuntimeModelScopeError(msg)
        return runtime_models.source.adapter_class, runtime_models.destination.adapter_class
    source = import_adapter(sync_instance=sync_instance, adapter=sync_instance.source)
    destination = import_adapter(sync_instance=sync_instance, adapter=sync_instance.destination)
    if source and destination:
        return source, destination
    missing = []
    if not source:
        missing.append(f"source adapter '{sync_instance.source.name}'")
    if not destination:
        missing.append(f"destination adapter '{sync_instance.destination.name}'")
    msg = f"Could not load the following adapter(s): {', '.join(missing)}"
    raise ImportError(msg)


def get_potenda_from_instance(  # pylint: disable=too-many-positional-arguments  # public API; callers may pass positionally
    sync_instance: SyncInstance,
    branch: str | None = None,
    verbosity: int | None = None,
    run_id: str | None = None,
    base_directory: Path | None = None,
) -> Potenda:
    """Create and return a Potenda instance based on the provided SyncInstance.

    When ``run_id`` is None, a fresh sortable identifier is allocated via
    ``generate_run_id()`` so each invocation gets its own cache directory.

    ``base_directory`` names the cache root explicitly, for a caller that owns the
    directory this run works in instead of deriving it from the environment or the
    working directory.
    """
    runtime_models = sync_instance._runtime_models
    source, destination = _adapter_classes(sync_instance, runtime_models)

    source_store = _in_memory_store(sync_instance)
    destination_store = _in_memory_store(sync_instance)

    source_kwargs = {
        "config": sync_instance.source_adapter_config(),
        "target": "source",
        "adapter": sync_instance.source,
        "internal_storage_engine": source_store,
    }
    if "infrahub" in sync_instance.source.name.lower():
        source_kwargs["branch"] = (sync_instance.source.settings or {}).get("branch") or branch or "main"

    try:
        src = source(**source_kwargs)
    except (ValueError, TypeError) as exc:
        msg = f"Error initializing {sync_instance.source.name.title()}Adapter: {exc}"
        raise ValueError(msg) from exc
    if runtime_models is not None and runtime_models.source is not None:
        bind_runtime_models(src, runtime_models.source.models)

    dest_kwargs = {
        "config": sync_instance,
        "target": "destination",
        "adapter": sync_instance.destination,
        "internal_storage_engine": destination_store,
    }
    dest_branch = destination_branch(sync_instance.destination.settings, sync_instance.destination.name, branch)
    if dest_branch is not None:
        dest_kwargs["branch"] = dest_branch

    try:
        dst = destination(**dest_kwargs)
    except (ValueError, TypeError) as exc:
        msg = f"Error initializing {sync_instance.destination.name.title()}Adapter: {exc}"
        raise ValueError(msg) from exc
    if runtime_models is not None:
        bind_runtime_models(dst, runtime_models.destination.models)

    # Single topological pass yields both the flat order and the tier layout
    # (tiers is None when an explicit `order` is configured).
    top_level, tiers = sync_instance.compute_order_and_tiers(_generic_peers_for_order(dst, runtime_models))

    rid = run_id or generate_run_id()
    rdir = stored_run_dir(sync_instance.name, rid, base_directory=base_directory)
    rdir.mkdir(parents=True, exist_ok=True)

    # Compute (and persist) the schema sub-hash *before* constructing Potenda so
    # the engine receives fully-formed cache identity rather than being mutated
    # into shape afterwards. Its **only** reader is incremental extraction:
    # `should_use_incremental` compares it against the prior run's, and a run whose
    # shape has changed re-extracts in full. `apply` does not read it — the plan
    # artifact's own gate is what an apply is refused by. Uses the destination
    # adapter's live schema (populated at __init__); falls back to
    # `sync_instance._cached_schema` for test seams.
    subhash = ""
    try:
        # pylint: disable-next=import-outside-toplevel  # deferred so a failed import degrades to no subhash
        from infrahub_sync.cache import compute_schema_subhash

        # pylint: disable-next=import-outside-toplevel  # same deferred import as above
        from infrahub_sync.cache.sidecars import SchemaHashFile

        schema = getattr(dst, "schema", None) or getattr(sync_instance, "_cached_schema", None)
        if schema:
            subhash = compute_schema_subhash(sync_instance, schema)
            SchemaHashFile(path=rdir / "schema-sub-hash.txt", value=subhash).save()
    except ImportError:
        pass  # cache extras not available — degrade silently

    return Potenda(
        destination=dst,
        source=src,
        config=sync_instance,
        top_level=top_level,
        tiers=tiers,
        verbosity=verbosity,
        run_dir=rdir,
        run_id=rid,
        cache_root=rdir.parent,  # .infrahub-sync-cache/<sync_name>/
        schema_subhash=subhash,
    )


class _PlanApplySource:
    """Stands in for the source adapter an apply never constructs.

    Apply reads no source (FR-012), so `PlanApplier.open_existing` neither imports nor
    instantiates one. `Potenda.__init__` assigns `top_level` onto
    its source, which a plain instance accepts; anything that would actually *use* the
    source raises immediately, so a change that reintroduces source access on the apply
    path fails loudly instead of quietly requiring the source's dependencies again.
    """

    def __getattr__(self, name: str) -> Any:
        msg = f"apply constructs no source adapter, so nothing on the apply path may read source.{name}"
        raise AttributeError(msg)


def _in_memory_store(sync_instance: SyncInstance) -> LocalStore:
    """Return the in-memory diffsync store one adapter uses.

    Raises:
        UnsupportedSyncStoreError: the configuration has a `store` block. V3 keeps sync data
            in memory only, so a configured store is refused and never replaced without notice.
    """
    if sync_instance.store is not None:
        raise UnsupportedSyncStoreError
    return LocalStore()


class PlanApplier:
    """The apply command's assembly seam: a stored run opened for applying.

    Apply executes a plan that already exists, against the destination it names, so this
    seam constructs the **destination adapter only** — a host holding destination
    credentials applies a reviewed plan without the source's dependencies, credentials or
    reachability. It locates the stored run directory without creating anything (AD026)
    and writes none of the run's sidecars: a stored run's files are the immutable
    provenance of the plan under apply. The worker execution path owns `run.json`.
    """

    def __init__(self, engine: Potenda, *, run_dir: Path, run_id: str) -> None:
        self.engine = engine
        self.run_dir = run_dir
        self.run_id = run_id

    @property
    def applied_plan_action_counts(self) -> dict[str, int]:
        """Return counts parsed from the in-memory artifact just applied."""
        counts = self.engine.last_applied_plan_action_counts
        if counts is None:
            msg = "PlanApplier completed without retaining action counts from the applied artifact."
            raise RuntimeError(msg)
        return counts

    @classmethod
    def open_existing(
        cls,
        sync_instance: SyncInstance,
        *,
        run_id: str,
        branch: str | None = None,
        verbosity: int | None = None,
        base_directory: Path | None = None,
    ) -> PlanApplier:
        """Open the stored run `run_id` of `sync_instance` for applying.

        `base_directory` names the cache root explicitly, for a caller that placed the
        run's directory itself rather than deriving its location.

        Raises:
            ImportError: the destination adapter could not be loaded.
            ValueError: the destination adapter could not be initialized.
        """
        runtime_models = sync_instance._runtime_models
        destination_class = (
            import_adapter(sync_instance=sync_instance, adapter=sync_instance.destination)
            if runtime_models is None
            else runtime_models.destination.adapter_class
        )
        if not destination_class:
            msg = f"Could not load the destination adapter '{sync_instance.destination.name}'"
            raise ImportError(msg)

        dest_kwargs: dict[str, Any] = {
            "config": sync_instance,
            "target": "destination",
            "adapter": sync_instance.destination,
            "internal_storage_engine": _in_memory_store(sync_instance),
        }
        dest_branch = destination_branch(sync_instance.destination.settings, sync_instance.destination.name, branch)
        if dest_branch is not None:
            dest_kwargs["branch"] = dest_branch
        try:
            destination = destination_class(**dest_kwargs)
        except (ValueError, TypeError) as exc:
            msg = f"Error initializing {sync_instance.destination.name.title()}Adapter: {exc}"
            raise ValueError(msg) from exc
        if runtime_models is not None:
            bind_runtime_models(destination, runtime_models.destination.models)

        # Apply executes the plan's operations in their stored order; the plan's run already logged this layout.
        top_level, tiers = sync_instance.compute_order_and_tiers(
            _generic_peers_for_order(destination, runtime_models), announce=False
        )

        # Located, never created: the run being applied already exists, and an apply that
        # allocated directories could manufacture the very run whose absence it should report.
        rdir = stored_run_dir(sync_instance.name, run_id, base_directory=base_directory)

        engine = Potenda(
            source=cast("Adapter", _PlanApplySource()),
            destination=destination,
            config=sync_instance,
            top_level=top_level,
            tiers=tiers,
            verbosity=verbosity,
            run_dir=rdir,
            run_id=run_id,
            cache_root=rdir.parent,
        )
        return cls(engine, run_dir=rdir, run_id=run_id)

    def apply_plan(
        self,
        *,
        ownership: WriteOwnership,
        config_version: str | None = None,
        expected_checksum: str | None = None,
        confirm_left_out: bool = False,
        progress: ApplyProgressObserver | None = None,
        start_after: int | None = None,
        resume: bool = False,
    ) -> ApplyRecord:
        """Apply the stored plan — the engine's contract, unchanged; writes no run file (AD069).

        This seam performs the apply's one read. The same object reaches the
        destination-binding precheck and the engine, so the bytes the binding was compared
        against, the bytes verified, and the bytes applied are the same bytes — a plan swapped
        under the run between two reads cannot be applied by an apply that checked the other
        copy (DBR-006).

        The binding precheck compares the manifest's recorded destination against the live
        adapter's and refuses on a mismatch. Plans without the recorded field, and destinations
        that expose no binding, skip the check.

        `expected_checksum` travels to the engine rather than being answered here, so the
        checksum the operator reviewed is compared with the artifact the apply loop consumes.
        `ownership` travels with it, required and without a default, because this seam
        assembles the apply and an apply assembled without a write-ownership boundary is
        an unguarded write. `progress` and `start_after` travel to the engine unchanged
        (spec 016); `None` for both applies the whole plan and reports nothing. `resume` travels
        to the engine unchanged too (spec 039, research R10).

        Raises:
            PlanVerificationError: the plan was computed against a different destination;
                nothing was written.
        """
        artifact = read_plan_artifact_bytes(self.run_dir)
        self._require_recorded_destination(artifact=artifact)
        return self.engine.apply_plan(
            ownership=ownership,
            config_version=config_version,
            artifact=artifact,
            expected_checksum=expected_checksum,
            confirm_left_out=confirm_left_out,
            progress=progress,
            start_after=start_after,
            resume=resume,
        )

    def check_plan(self, *, config_version: str | None = None) -> PlanCheck:
        """Run every pre-write check `apply_plan` runs, on one read of the artifact, and write nothing.

        The same two steps `apply_plan` takes before its loop — the destination-binding
        precheck, then the engine's gate — on the same single read, so `verify` fails on
        exactly the checks `apply` refuses on (SC-004). No ownership is taken and no
        destination write method is called.

        The returned checks include `destination_binding` only when the comparison ran:
        a plan that predates the field, or a destination that exposes no binding, skips it.

        Raises:
            PlanVerificationError: a check failed; `checks` on the error names it.
            Any error `Potenda.check_plan` raises.
        """
        artifact = read_plan_artifact_bytes(self.run_dir)
        compared = self._require_recorded_destination(artifact=artifact)
        result = self.engine.check_plan(run_id=self.run_id, config_version=config_version, artifact=artifact)
        if not compared:
            return result
        return PlanCheck(loaded=result.loaded, checks=ordered_checks((*result.checks, "destination_binding")))

    def _require_recorded_destination(self, *, artifact: RawPlanArtifact) -> bool:
        """The apply-time destination-binding guard, on the seam that owns apply-specific assembly.

        Here rather than inside `Potenda.apply_plan` because the check's subject is the
        destination this seam constructed. It answers about `artifact` — the same object the
        engine verifies and applies — rather than a read of its own.

        Returns whether the comparison ran and passed: `False` when it was skipped (a plan
        without the recorded field, a destination that exposes no binding).
        """
        live = getattr(self.engine.destination, "destination_binding", None)
        failure = destination_binding_failure(run_id=self.run_id, artifact=artifact, live=live)
        if failure is None:
            mapping = manifest_mapping_or_none(artifact.manifest_bytes)
            return live is not None and mapping is not None and mapping.get("destination_binding") is not None
        msg = (
            f"The plan of run {self.run_id!r} is bound to a different destination than this "
            f"apply would write to: expected {failure.expected}; found {failure.found}. "
            f"Nothing was written."
        )
        raise PlanVerificationError(msg, next_action=failure.next_action, checks=[failure.check])
