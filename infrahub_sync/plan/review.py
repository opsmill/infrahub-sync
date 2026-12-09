"""The review surface: FR-029's single supported reading entry point.

`read_saved_plan` returns **data** — never rendered text — so a caller consumes a saved plan
without parsing output, and the command-line review mode is a thin renderer over this object
that re-implements no reading, filtering or summarizing (FR-029).

It constructs **no adapter**, extracts nothing, takes **no** pipeline lock, creates or
modifies nothing in the run directory, and never mutates run state (FR-008, AD021, AD031).
A plan that would fail apply verification is **rendered anyway**, with a verification note
saying why — and with `checksum_ok` false when the failing check is the checksum itself; a
plan bound to a torn source snapshot checksums clean and is disclosed by the note alone
(FR-010). The one bound is an operation whose `action` this version cannot interpret, which
is refused while reading (AD031, AD055).

Two obligations sit on the **renderer**, not here: turning an empty `operations(kind=…)`
result into FR-006's error, and annotating `deletes_not_executed`. Both are presentation
rules, and a programmatic caller must not have to catch an exception to learn a count
(AD058).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from infrahub_sync.cache.paths import cache_root_for, run_dir
from infrahub_sync.plan.checksum import compute_plan_checksum
from infrahub_sync.plan.errors import UnknownPlanKindError, UnknownRunIdentifierError, UnsafeRunIdentifierError
from infrahub_sync.plan.models import PlanReport, PlanSummary
from infrahub_sync.plan.reader import (
    RUN_ID_LISTING_LIMIT,
    load_plan_artifact,
    run_id_listing_text,
    stat_or_unreadable,
    stored_run_ids,
)
from infrahub_sync.plan.verify import manifest_mapping_or_none, plan_checksum_failure, source_snapshot_failures
from infrahub_sync.plan.writer import MANIFEST_FILE_NAME, PLAN_DIR_NAME

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from infrahub_sync import SyncConfig
    from infrahub_sync.plan.models import LastChangeRecord, PlanManifest, PlannedOperation, VerificationFailure
    from infrahub_sync.plan.reader import RawPlanArtifact

# Re-exported from the reader, which owns the bound and the enumeration's wording because
# FR-008 puts the same enumeration on the arm that module raises (AD073). Kept importable from
# here: this is the module the review surface is read from.
__all__ = [
    "RUN_ID_LISTING_LIMIT",
    "ChecksumMismatchRefusal",
    "SavedPlan",
    "artifact_checksum",
    "expected_checksum_refusal",
    "read_saved_plan",
    "require_stored_run",
    "resolve_run_directory",
]


class SavedPlan:
    """One saved plan, read back as data (FR-029).

    Attributes:
        manifest: The manifest as read, tolerated unknown fields included (FR-027).
        checksum_ok: Whether the recomputed `plan_checksum` matches the recorded one — that
            check alone, and not a verdict on the whole artifact: the checksum covers the
            manifest and the operations file and says nothing about the source snapshot, so
            a run bound to a torn snapshot has `checksum_ok` true and a note. Reported,
            never a refusal: review renders a plan that would fail verification rather than
            withholding it (AD031).
        verification_notes: Human-readable notes about any check that did not pass — the
            plan checksum, and the source-snapshot binding FR-010 puts on this path too.
            An empty list is the only "nothing to report" answer.
        last_changes: The records of `last_changes.jsonl`: who last changed each field each
            update proposes to change, and when (FR-007). `None` for a plan without the file,
            which review shows without last-change data. A file that does not match the
            manifest's digest or count is refused while reading, not noted. A file that
            matches but holds a bad record is `None` too, with a verification note naming
            the first bad line and the reason.
        report: The lines of `report.jsonl` (plan format 4, spec 007): problems, left-out
            records and kept records, in the report's order. Empty for a format 2 or 3 plan.
            The reader has checked them against the manifest's digest and counts.
    """

    def __init__(
        self,
        *,
        manifest: PlanManifest,
        operations: Iterable[PlannedOperation],
        checksum_ok: bool,
        verification_notes: Iterable[str],
        declared_kinds: Iterable[str] | None = None,
        last_changes: Iterable[LastChangeRecord] | None = None,
        report: Iterable[Mapping[str, Any]] = (),
    ) -> None:
        self.manifest = manifest
        self.report = tuple(dict(line) for line in report)
        self.last_changes = None if last_changes is None else list(last_changes)
        self.checksum_ok = checksum_ok
        self.verification_notes = list(verification_notes)
        self._operations = list(operations)
        # `None` means no configuration was supplied, so declaration is unknowable and the
        # plan's own kinds are the only vocabulary available.
        self._declared_kinds = None if declared_kinds is None else frozenset(declared_kinds)

    @property
    def _plan_kinds(self) -> set[str]:
        """The destination kinds the plan actually holds operations for."""
        return {operation.kind for operation in self._operations}

    def summary(self) -> PlanSummary:
        """Return the counts a review renders, plus AD056's two disclosure fields.

        `delete_operations_computed` is carried up from the manifest and
        `deletes_not_executed` is the plan's delete count. Both are derived **on read**, so
        the artifact format and `plan_checksum` are untouched. Without the first, a plan
        whose whole delete class was never computed renders identically to a plan that has
        no deletes, and FR-015's "explicit and reviewable" claim is carried by nothing.
        """
        by_action: dict[str, int] = {}
        by_kind: dict[str, int] = {}
        for operation in self._operations:
            by_action[operation.action] = by_action.get(operation.action, 0) + 1
            by_kind[operation.kind] = by_kind.get(operation.kind, 0) + 1
        # Spec 007 FR-007: the report's counts. A format 2 or 3 plan has no report and could
        # not check Dropdown values; a format 4 manifest records `false` only when it could not.
        has_report = self.manifest.report is not None
        counts = PlanReport.from_lines(self.report).summary_counts() if has_report else {}
        return PlanSummary(
            by_action=dict(sorted(by_action.items())),
            by_kind=dict(sorted(by_kind.items())),
            total=len(self._operations),
            delete_operations_computed=self.manifest.delete_operations_computed,
            deletes_not_executed=by_action.get("delete", 0),
            dropdown_values_checked=has_report and self.manifest.dropdown_values_checked is not False,
            **counts,
        )

    def operations(self, *, kind: str | None = None) -> list[PlannedOperation]:
        """Return the plan's operations, optionally narrowed to one destination kind.

        A `kind` the configuration **declares** but the plan holds no operation for returns
        `[]` — a legitimate answer. Only a `kind` the configuration does **not** declare
        raises (AD058). When no configuration was supplied, declaration is unknowable and
        the plan's own kinds are the vocabulary.

        Raises:
            UnknownPlanKindError: the configuration was supplied and does not declare `kind`
                — whether or not the plan holds operations for it — or no configuration was
                supplied and the plan does not hold it. The message lists the kinds the plan
                does hold, so the operator picks from what exists rather than guessing again
                (AD059).
        """
        if kind is None:
            return list(self._operations)
        held = self._plan_kinds
        # Where a configuration was supplied it is the *sole* authority on which kinds exist
        # for this synchronization, so an undeclared kind raises whether or not the plan
        # happens to hold operations for it — a plan can outlive the configuration that
        # produced it, and answering for a kind the operator has since removed reports on a
        # synchronization that no longer exists. Only without a configuration is declaration
        # unknowable, and there the plan's own kinds are the vocabulary.
        vocabulary = held if self._declared_kinds is None else self._declared_kinds
        if kind not in vocabulary:
            held_text = ", ".join(sorted(held)) if held else "<none: the plan contains no operations>"
            msg = (
                f"No destination kind {kind!r} is declared for this synchronization. The plan holds "
                f"operations for: {held_text}."
            )
            raise UnknownPlanKindError(msg)
        return [operation for operation in self._operations if operation.kind == kind]


def _run_directory_exists(directory: Path) -> bool:
    """Whether `directory` exists, raising rather than answering `False` when unreadable.

    `stat_or_unreadable` is used instead of `Path.is_dir()` for the reason given at its own
    definition: `is_dir()` swallows `PermissionError` and answers `False`, which would
    present an unreadable run as an unknown one and send the operator to the wrong remedy
    (AD036).
    """
    return stat_or_unreadable(directory, description="run directory") is not None


def _unknown_run_error(
    sync_name: str, run_id: str, expected_artifact: Path, *, base_directory: Path | None = None
) -> UnknownRunIdentifierError:
    """Build the unknown-run refusal, with the enumeration AD073 requires (AD059).

    The enumeration's wording is the reader's, because FR-008 requires the same listing when a
    run is located but holds no plan artifact — a verdict `require_plan_directory` raises — and
    two hand-written listings would drift.
    """
    cache_root = cache_root_for(sync_name, base_directory=base_directory)
    stored = stored_run_ids(cache_root)
    msg = (
        f"No run {run_id!r} is stored for synchronization {sync_name!r}: the plan artifact was "
        f"expected at {expected_artifact}. {run_id_listing_text(stored, cache_root=cache_root)}"
    )
    if not stored:
        return UnknownRunIdentifierError.no_runs(msg, sync_name=sync_name)
    return UnknownRunIdentifierError(msg)


def _snapshot_note(failure: VerificationFailure) -> str:
    """Render one source-snapshot failure as a review note (FR-010).

    The note carries the three things FR-010 requires of every torn-artifact refusal —
    which part is torn (the failure's `expected` and `found` both lead with the snapshot's
    run-relative path), the expected and found values, and the next action — because the
    review path is one of the two paths a torn artifact is reachable from.
    """
    return (
        f"The source-snapshot binding does not hold: expected {failure.expected}; found "
        f"{failure.found}. Applying this run would refuse. {failure.next_action}"
    )


def resolve_run_directory(sync_name: str, run_id: str, *, base_directory: Path | None = None) -> Path:
    """Return where a run's directory would be, refusing an identifier that is not one segment.

    The **single** translation site for the cache layout's traversal guard. `run_dir` applies
    `_require_safe_segment` to **both** arguments (`infrahub_sync.cache.paths`), so a `..` or
    absolute value is rejected before any path is joined — as a `ValueError`, which every
    command reaching a stored run would otherwise show as a raw traceback while its every other
    bad-identifier verdict is one designed line. Translating it here means no guard has to catch
    a second exception type to stay one line of output.

    It answers about the identifier alone and says nothing about whether the run exists, which
    is what lets `diff --run-id` — where a *fresh* identifier is the normal case — reach the
    same refusal as the commands that require the run to be there already.

    Raises:
        UnsafeRunIdentifierError: the identifier is not a single path segment.
    """
    try:
        return run_dir(sync_name, run_id, base_directory=base_directory)
    except ValueError as exc:
        msg = (
            f"Run identifier {run_id!r} is not usable: a run id names one directory under the "
            f"synchronization's cache root, so it cannot contain '/' or '..' segments or be an "
            f"absolute path ({exc})."
        )
        raise UnsafeRunIdentifierError(msg) from exc


def require_stored_run(sync_name: str, run_id: str, *, base_directory: Path | None = None) -> Path:
    """Return the run's directory, refusing with the enumerated message when it is absent.

    The **single** raising site for the unknown-run refusal, shared by the review path below
    and by the CLI's apply guard, so AD073's bounded enumeration and AD059's next action are
    written once and cannot drift between the two commands an operator reaches them from.

    Raises:
        UnsafeRunIdentifierError: the identifier is not a single path segment.
        UnknownRunIdentifierError: no run with that identifier is stored. The message lists
            the most recent stored identifiers, or states plainly that the sync has no
            stored runs at all (AD073).
        PlanArtifactUnreadableError: the run directory or the cache root exists but could
            not be examined or listed (AD036).
    """
    directory = resolve_run_directory(sync_name, run_id, base_directory=base_directory)
    if not _run_directory_exists(directory):
        raise _unknown_run_error(
            sync_name,
            run_id,
            directory / PLAN_DIR_NAME / MANIFEST_FILE_NAME,
            base_directory=base_directory,
        )
    return directory


def artifact_checksum(artifact: RawPlanArtifact) -> str | None:
    """Recompute a plan's checksum from the bytes it was read as, or `None` when it cannot be.

    Recomputed rather than read out of the manifest: the checksum comparison asks whether these
    are the bytes that were reviewed, and the manifest's recorded value is only a claim about them —
    one the pre-apply verifier is what tests. The mapping step is the verifier's own
    `manifest_mapping_or_none` rather than a second copy of it here: a copy caught
    `JSONDecodeError` alone, and non-UTF-8 manifest bytes raise `UnicodeDecodeError` from
    `json.loads`, which left the refusal above it as a bare traceback.
    """
    if artifact.operations_bytes is None:
        return None
    mapping = manifest_mapping_or_none(artifact.manifest_bytes)
    if mapping is None:
        return None
    return compute_plan_checksum(mapping, artifact.operations_bytes)


class ChecksumMismatchRefusal(NamedTuple):
    """Why the reviewed checksum does not match the plan, with the cause and the remedy kept apart.

    Split because the two callers frame a refusal differently: the command prints one line,
    and the engine raises a taxonomy error that appends `next_action` itself (AD059). One
    joined string would have to be taken apart again by one of them.
    """

    reason: str
    next_action: str

    @property
    def text(self) -> str:
        """The refusal as the single line the taxonomy would render for it."""
        return f"{self.reason} Next action: {self.next_action}"


def expected_checksum_refusal(
    *, artifact: RawPlanArtifact, run_id: str, expected: str, destination_contacted: bool = False
) -> ChecksumMismatchRefusal | None:
    """Return why `artifact` is not the plan whose checksum is `expected`, or `None` when it is.

    The operator's half of the immutability guarantee: immutable generations stop a plan being
    replaced under its run id, and the reviewed checksum names the exact bytes that were reviewed — for a
    plan reviewed on one host and applied on another, or a pipeline that carries the checksum
    forward rather than the run id alone. Surrounding whitespace and hex case are tolerated;
    nothing else about `expected` is interpreted.

    The subject is the artifact **as read**, never a run directory, so the caller decides which
    bytes the checksum is compared with — and the authoritative answer is the one given about the
    bytes that are applied.

    It fails **closed**. A plan that cannot be hashed is refused rather than passed on to the
    pre-apply verifier, which tests the artifact's self-consistency and never compares the
    operator's value: passing it on would skip the checksum comparison, not defer it.

    Args:
        artifact: The plan artifact's bytes, as read.
        run_id: The run the refusal names.
        expected: The checksum of the plan the operator reviewed.
        destination_contacted: Whether a destination has been constructed by the time this
            answer is given. It selects the assurance the refusal may truthfully make; both
            forms promise that nothing was written.

    Returns:
        A `ChecksumMismatchRefusal`, or `None`. It raises nothing of its own, so the caller
        decides how a refusal reaches its operator and nothing here renders it a second way.
    """
    assurance = (
        "Nothing was written to the destination."
        if destination_contacted
        else "Nothing was written and no destination was contacted."
    )
    actual = artifact_checksum(artifact)
    reviewed = expected.strip().lower()
    if actual is None:
        return ChecksumMismatchRefusal(
            reason=(
                f"The plan stored for run {run_id!r} could not be hashed, so the checksum you reviewed "
                f"cannot be checked: the artifact's manifest or operations file is missing, "
                f"unreadable or unparseable. {assurance}"
            ),
            next_action=(
                f"Review the stored plan with `runs plan {run_id}`, which names what the "
                f"artifact is missing, then re-plan under a fresh run id, review the plan that replaces it "
                f"and apply it with its checksum."
            ),
        )
    if actual == reviewed:
        return None
    return ChecksumMismatchRefusal(
        reason=(
            f"The plan stored for run {run_id!r} is not the plan you reviewed: "
            f"--expected-checksum names {reviewed!r} and the stored artifact hashes to "
            f"{actual!r}. {assurance}"
        ),
        next_action=(
            f"Review the stored plan with `runs plan {run_id}` and apply it with its checksum, or "
            f"apply the run whose checksum you reviewed."
        ),
    )


def read_saved_plan(
    *,
    sync_name: str,
    run_id: str,
    config: SyncConfig | None = None,
    base_directory: Path | None = None,
) -> SavedPlan:
    """Read the plan artifact stored for one run and return it as data (FR-029).

    Args:
        sync_name: The synchronization's name, used to locate its cache root.
        run_id: The stored run to read.
        config: Optional, and used for **one** thing: deciding whether a `kind` filter names
            a kind the configuration declares (FR-006). Review is otherwise
            configuration-independent once the run is located.
        base_directory: Optional explicit cache root, for a caller that owns the run's
            directory rather than deriving it from the environment or the working
            directory.

    Returns:
        A `SavedPlan`. Data, never rendered text, so SC-010's canary scan can scan the
        returned value as data rather than parsed output.

    Raises:
        UnsafeRunIdentifierError: the identifier is not a single path segment.
        UnknownRunIdentifierError: no run with that identifier is stored. The message lists
            the most recent stored identifiers, or states plainly that the sync has no
            stored runs (AD073).
        PlanFormatV1Error: the run exists but holds no `plan/` directory (FR-019).
        PlanArtifactTornError: the artifact is present but incomplete (FR-010), or its
            `last_changes.jsonl` is absent or does not match the manifest's digest or count
            (FR-007).
        PlanFormatVersionError: the artifact's `format_version` is unsupported (FR-027).
        PlanArtifactUnreadableError: a path exists but could not be read (AD036).
        UnsupportedOperationActionError: an operation's `action` is outside `ACTIONS`. The
            review path refuses here, with the same message the apply path shows: this is
            the one bound on AD031's "review renders rather than refuses", which is scoped
            to verification failures (AD055).
    """
    directory = require_stored_run(sync_name, run_id, base_directory=base_directory)

    loaded = load_plan_artifact(directory)
    # Both checks below are routed through the verifier's own implementations rather than
    # recomputed here, so the review verdicts and the apply refusals cannot drift (FR-010).
    checksum_failure = plan_checksum_failure(
        run_id=run_id,
        manifest_mapping=loaded.manifest_mapping,
        operations_bytes=loaded.operations_bytes,
    )
    notes: list[str] = []
    if checksum_failure is not None:
        notes.append(
            f"The plan checksum does not match: the manifest records {checksum_failure.expected!r} "
            f"and the artifact's contents hash to {checksum_failure.found!r}. "
            f"{checksum_failure.next_action}"
        )
    # FR-010's snapshot half, on the review path. The plan checksum covers the manifest and
    # the operations file and says nothing about the snapshot the plan was computed against,
    # so without this a run whose snapshot was deleted or truncated renders `checksum: OK`
    # with no note — a safety check reporting a result it never computed.
    notes.extend(
        _snapshot_note(failure)
        for failure in source_snapshot_failures(run_id=run_id, run_dir=directory, mapping=loaded.manifest_mapping)
    )
    # A last-change file that matches its digest but holds a bad record is display-only
    # data the apply never reads, so review shows the operations, this one warning and no
    # last-change details, rather than refusing the plan (FR-007).
    if loaded.last_changes_problem is not None:
        notes.append(f"{loaded.last_changes_problem}; last-change details are not shown")
    declared_kinds = None if config is None else [entry.name for entry in config.schema_mapping]
    return SavedPlan(
        manifest=loaded.manifest,
        operations=loaded.operations,
        checksum_ok=checksum_failure is None,
        verification_notes=notes,
        declared_kinds=declared_kinds,
        last_changes=loaded.last_changes,
        report=loaded.report,
    )
