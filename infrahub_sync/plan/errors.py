"""The plan-artifact error taxonomy.

Every failure on a plan-artifact path is one of the classes below, and each tells the
operator what to do next: `PlanArtifactError` declares `next_action` on the base class and
constructing a subclass without a non-empty one raises `TypeError` (AD059). The taxonomy
table in `dev/specs/archive/001-plan-artifact-saved-apply/contracts/plan-reader-api.md`
fixes the wording. Callers may override it with the `next_action` keyword, which is how
`SourcePeerUnresolvedError` routes its two conditions to two remedies (AD082).

`SkippedDeleteOperation` is the one class here that is **not** a failure: it is the control
signal a destination write surface raises if it is ever handed a recorded delete. It sits
outside `PlanArtifactError` so no caller reads it as an error or asks it for a remedy
(AD055).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from infrahub_sync.client.models import SCHEMA_CHANGED_NEXT_ACTION

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub_sync.plan.models import ApplyRecord, CheckName


class SkippedDeleteOperation(Exception):  # noqa: N818 — a control signal, not an error
    """A recorded delete a write surface declines to execute (FR-016, FR-017, AD055).

    The **defensive** half of the contract: applying deletes is not supported, so a write
    surface handed a `delete` must raise this rather than touch the
    destination. Nothing catches it in product code and the apply loop never raises it —
    `Potenda.apply_plan` recognizes a delete itself, records the identifier and continues.

    The skip accounting is the **apply loop's**, not this signal's: a caller that dispatches
    a delete straight to a write surface gets this raise and nothing more — no identifier
    recorded, no run completed. It is a designed limitation rather than a failure, so it sits
    outside `PlanArtifactError` and carries no `next_action`.
    """


class PlanArtifactError(Exception):
    """Base class for every plan-artifact failure.

    Subclasses declare `next_action` in their own body. The message a subclass is
    constructed with names the cause; the next action is appended to it, so a
    caller that prints the exception shows the remedy too.
    """

    # Subclasses MUST override this with a non-empty, class-level declaration.
    next_action: str = ""

    # Whether the operation this refusal belongs to reached a destination mutation (S6).
    #
    #   `None`  — unknown, and the reading that never understates what reached the
    #             destination. The default, and what every failure meant before this.
    #   `False` — the operation attempted no destination mutation, or the destination
    #             proved it wrote nothing. Only a refusal raised *before* the SDK write, or
    #             one carrying the server's own not-found, may claim this.
    #
    # `True` is deliberately not used: an operation that failed *after* dispatching is
    # exactly the case that cannot be known, and `None` already says so.
    wrote: bool | None = None

    def __init__(self, message: str, *, next_action: str | None = None, wrote: bool | None = None) -> None:
        effective = type(self).next_action if next_action is None else next_action
        if not effective:
            msg = (
                f"{type(self).__name__} declares no next_action. Every member of the plan-artifact "
                "taxonomy must declare a non-empty class-level `next_action` (AD059), or be "
                "constructed with the `next_action` keyword."
            )
            raise TypeError(msg)
        self.message = message
        self.next_action = effective
        if wrote is not None:
            self.wrote = wrote
        super().__init__(f"{message} Next action: {effective}")


class PlanFormatV1Error(PlanArtifactError):
    """The run holds no `plan/` directory at all.

    Usually because the run predates this format, but the same verdict covers a `plan/` that
    was never written or has since been removed — a run directory archived without it, most
    often. The remedy is the same for all three, which is why they are one class.
    """

    next_action = "Re-run `plan` for this sync to rebuild the plan artifact in the current format."


class PlanArtifactTornError(PlanArtifactError):
    """The artifact is present but incomplete, inconsistent, or unreadable as a record set."""

    next_action = "Re-run `plan` for this sync to rebuild the plan artifact; the partial one cannot be repaired."


class PlanFormatVersionError(PlanArtifactError):
    """The manifest declares a `format_version` this version of the tool does not support."""

    next_action = (
        "Re-run `plan` for this sync to rebuild the plan artifact with this version of "
        "infrahub-sync, or apply it with the version that wrote it."
    )


class PlanFormatApplyUnsupportedError(PlanArtifactError):
    """The plan is readable and reviewable, but too old to apply.

    A format-2 plan records no destination `id` on its updates, and an update is keyed by
    that id. Applying one would fall back to a create-shaped convergent upsert whose
    payload may omit an HFID component — the measured silent-duplicate case. The plan is
    still worth reading, so the refusal happens at `apply` and not at the reader.

    Raised before the first operation is dispatched, so the destination was not touched.
    """

    next_action = (
        "Re-run `plan` for this sync to produce a plan in the current format, then review and apply "
        "that plan. The destination was not touched."
    )


# The product run ID form (`infrahub_sync.service.flow`), for a run ID copied into guidance.
_GUIDANCE_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class LeftOutConfirmationRequiredError(PlanArtifactError):
    """The plan leaves out records, and the apply did not confirm that they were reviewed.

    Spec 007 FR-010: the Sync API refuses such an apply, and the engine refuses it again so
    a direct Python caller cannot skip the confirmation. Raised before the first operation
    is dispatched, so the destination was not touched.
    """

    next_action = (
        "Review the records the plan leaves out with `infrahub-sync runs plan <run_id> --problems` and "
        "`--left-out`, then confirm the apply with `--confirm-left-out` (`confirm_left_out=True`)."
    )
    wrote = False

    def __init__(self, left_out: int, *, run_id: str) -> None:
        self.left_out = left_out
        super().__init__(
            f"The plan of run {run_id!r} leaves out {left_out} records, and the apply did not confirm "
            "that they were reviewed. Nothing was written to the destination.",
            # A run ID outside the product run ID form (a newline, a control sequence) is not
            # copied into the guidance, which is printed as it is.
            next_action=type(self).next_action.replace(
                "<run_id>", run_id if _GUIDANCE_RUN_ID.fullmatch(run_id) else "<run_id>"
            ),
        )


class MissingDestinationIdError(PlanArtifactError):
    """An update was derived for an object whose destination id the plan cannot record.

    Either the destination store holds no object for the identity, or the object it holds
    carries no `local_id`. Recording the update without an id would leave apply to key it
    the way a create is keyed, which is the case that silently duplicates.
    """

    next_action = (
        "Re-run `plan` with a full destination extract so the destination objects carry their ids, and "
        "check that the destination load populates `local_id` for this kind."
    )


class PlanArtifactUnreadableError(PlanArtifactError):
    """An artifact path could not be turned into the bytes or rows it should hold.

    Two conditions, neither of which is the path being *absent* — that is a separate verdict
    with a separate remedy (AD036):

    - a permission or I/O failure stopped the path from being read at all;
    - the path was read, but its bytes are not the Parquet table they claim to be.

    The class-level next action fits the first; the second overrides it at the raise site.
    """

    next_action = "Check permissions and ownership on the named path, then retry."


class UnknownRunIdentifierError(PlanArtifactError):
    """No run with the requested identifier is stored for this synchronization (FR-008, AD073).

    Two arms, because the remedies differ. When runs **do** exist, the remedy is one of the
    identifiers the message lists. When the cache root is absent or holds no runs, "pick from
    the list" is a dead end, so that arm names the command that produces a plan instead —
    use `no_runs()` for it.
    """

    next_action = "Re-run naming one of the run identifiers listed above."

    NO_RUNS_NEXT_ACTION = (
        "Run `infrahub-sync plan --config {sync_name} --version VERSION` for this sync to produce a plan first."
    )

    @classmethod
    def no_runs(cls, message: str, *, sync_name: str) -> UnknownRunIdentifierError:
        """Build the arm for a sync whose cache root is absent or holds no run directories."""
        return cls(message, next_action=cls.NO_RUNS_NEXT_ACTION.format(sync_name=sync_name))


class PlanGenerationExistsError(PlanArtifactError):
    """The run already holds a committed plan generation, which is never overwritten.

    A run id whose `plan/manifest.json` exists names a plan a human may already have
    reviewed, and the checksum of a rewritten generation proves the integrity of the *new*
    files rather than identity with the ones that were reviewed. So re-planning
    into an occupied run id is refused and re-planning means a fresh run id.

    The condition is `manifest.json`'s presence and nothing else, because the manifest is
    the artifact's commit point (AD014): a run whose operations file was written but whose
    manifest never was holds no committed generation, so it stays retryable under the same
    run id.
    """

    next_action = (
        "Re-run `plan` so the new plan is written under a fresh run id. To use the "
        "existing plan instead, review it with `runs plan <run-id>` or apply it with "
        "`apply <run-id> --expected-checksum <checksum>`."
    )


class UnsafeRunIdentifierError(PlanArtifactError):
    """A run identifier is not a single path segment.

    A value carrying `/` or `..`, or an absolute path, is rejected by the cache-layout guard
    (`infrahub_sync/cache/paths.py`) with a `ValueError` — which reached the operator as a raw
    traceback out of two commands whose every other bad-identifier verdict is one designed
    line. It is easy to produce: pasting a run *path* where a run *id* goes, which the
    `Cached run <id> at <dir>` line invites. Inside the taxonomy it carries its own remedy
    like every other refusal (AD059).
    """

    next_action = (
        "Pass only the run identifier — the last component of the run directory's path — with no '/' or '..' segments."
    )


class UnknownPlanKindError(PlanArtifactError):
    """A `kind` filter selects nothing, from either of the two conditions that can cause it.

    **Undeclared** — the configuration does not declare that kind — is raised by the reader.
    **Declared but unrepresented** — the configuration declares it and the plan simply holds
    no operation for it — is raised by the **renderer**, because the reader answers `[]`
    there by design: FR-029 requires a programmatic caller to consume the result as data,
    and forcing one to catch an exception to learn a count is a presentation rule leaking
    into the data interface (AD058).

    One class, because the operator's remedy is the same in both — pick a kind the plan
    holds, which both messages list — while the messages themselves stay distinguishable so
    the operator can tell a typo from an empty class of work.
    """

    next_action = "Re-run naming one of the destination kinds listed above."


class UnsupportedOperationActionError(PlanArtifactError):
    """An operation record's `action` falls outside the closed action vocabulary."""

    next_action = (
        "Re-run `plan` for this sync to rebuild the plan artifact with this version of infrahub-sync, "
        "which is the only version that can be relied on to interpret it."
    )


class DuplicateOperationIdError(PlanArtifactError):
    """Two operations in one plan share an operation identifier."""

    next_action = (
        "The plan is pathological — two operations address the same object with the same action: "
        "correct the schema mapping that produced them."
    )


class UnserializablePayloadValueError(PlanArtifactError):
    """A value reached `canonical_value` whose Python type is outside its table."""

    next_action = (
        "Narrow the field's mapping, or add the type to the canonical-value table; the artifact "
        "cannot be written deterministically without it."
    )


class PeerNotFoundError(PlanArtifactError):
    """A peer identity matches no object at the destination.

    A **destination** miss, resolved at apply time. A peer missing from the loaded
    **source** store at plan time is `SourcePeerUnresolvedError`, whose remedy is a
    different one (AD071).
    """

    # Raised before the SDK write on the planned-write surface, so no mutation was
    # attempted for the operation it refuses (S6).
    wrote = False

    next_action = "Create the peer at the destination, or re-plan so the same plan creates it."

    def __init__(self, message: str, *, next_action: str | None = None, peer_kind: str | None = None) -> None:
        super().__init__(message, next_action=next_action)
        # The kind of the peer, which a failure record names (spec 007 FR-018).
        self.peer_kind = peer_kind


class PeerAmbiguousError(PlanArtifactError):
    """A peer identity matches more than one object at the destination."""

    # Raised before the SDK write on the planned-write surface, so no mutation was
    # attempted for the operation it refuses (S6).
    wrote = False

    next_action = (
        "The destination kind's identity is not unique for these values: de-duplicate at the "
        "destination, or narrow the mapping's identifiers."
    )

    def __init__(self, message: str, *, next_action: str | None = None, peer_kind: str | None = None) -> None:
        super().__init__(message, next_action=next_action)
        # The kind of the peer, which a failure record names (spec 007 FR-018).
        self.peer_kind = peer_kind


class UnaccountedIdentityComponentError(PlanArtifactError):
    """A destination kind's human-friendly-ID component is not accounted for (AD051).

    The apply-time counterpart of FR-024's plan-time warning, raised before the write is
    issued so an AD042-class regression fails loudly instead of duplicating silently. The
    message names the kind and **which** component is missing, which is the whole reason
    this check is defined per component rather than as a single keyedness test.
    """

    # Raised before the SDK write on the planned-write surface, so no mutation was
    # attempted for the operation it refuses (S6).
    wrote = False

    next_action = (
        "Re-plan so the plan's identity for that kind supplies the named component, or add it to that "
        "kind's `identifiers` in the schema mapping."
    )


class UnkeyedCreateRefusedError(PlanArtifactError):
    """A create cannot be proven to key itself, so it is refused before **its own** write.

    A create carries no destination id: the server matches it on the human-friendly-ID
    components present in the payload. A payload missing one component does **not** match
    the existing object — the server reports `ok: true` and creates a second one — so the
    completeness has to be proven here rather than detected afterwards.

    Two arms for a kind with an HFID: every component's field must be named by the
    operation's identity, and every one of those must carry a usable value. A kind with no
    HFID cannot converge on one at all, and is allowed only where a declared uniqueness
    constraint is fully covered by the operation's identity — the destination refuses the
    duplicate in that case.

    The refused operation attempts no destination mutation of its own, which is what
    `wrote = False` claims and all it claims. Operations applied **earlier in the same plan**
    stay written and are listed in the record's `applied_operations`; the apply is sequential
    and stops here, so the destination is not as the plan describes it. The run is `failed`
    rather than interrupted, and needs no reconciliation — there is no uncertainty about what
    this operation did, only a plan that was not finished.
    """

    wrote = False

    next_action = (
        "Re-plan so the operation's identity names every human-friendly-ID component of the destination "
        "kind and each one carries a value. A kind that declares no human-friendly ID needs a uniqueness "
        "constraint its identity covers, or its objects must be created at the destination directly."
    )


class DestinationIdentityCollisionError(PlanArtifactError):
    """A create shares a destination key with a distinct source record or create.

    The sync distinguishes these source objects; the destination cannot. Applying them
    would converge them onto a single object and lose the surplus silently, at exit 0. Only
    creates trigger refusal: an update is keyed by its recorded destination id.
    Its source identity still participates in proving whether a create is lossy,
    as does an unchanged record in the full loaded source population.
    """

    wrote = False

    next_action = (
        "Correct the schema mapping so each source object projects onto its own destination identity — "
        "usually by mapping the attribute that distinguishes them — then re-run `plan`."
    )


class StaleDestinationIdError(PlanArtifactError):
    """An update named a destination object that no longer exists.

    The destination answered the id-carrying upsert with `NODE_NOT_FOUND` /
    `extensions.http_status` 404. That path creates nothing, so the refusal is **proven**
    not to have written even though it is raised after the write was attempted — which is
    why it carries `wrote = False` while an ordinary transport failure does not.

    The object was deleted or replaced between the plan and the apply. Re-planning records
    the current id, or records a create where the object is genuinely gone.

    As with any refusal inside the apply loop, `wrote = False` is about **this** operation.
    Operations applied earlier in the same plan stay written and are listed in the record's
    `applied_operations`.
    """

    wrote = False

    next_action = (
        "Re-run `plan` for this sync to record the destination's current ids, then review and apply the "
        "new plan. This operation wrote nothing; any operation applied before it stays written."
    )


class WriteRequestShedError(PlanArtifactError):
    """Infrahub shed a write request under load and ran none of its mutations (spec 039, FR-021, research R8).

    Infrahub writes an HTTP 429 answer with the header `X-Infrahub-Admission: shed` before any
    handler runs, so the request wrote nothing. Raised when the resends of such a request are
    used up, are turned off, or end because the apply stopped. A relationship change sent after
    its node's `Update` was confirmed has `wrote` set to `None` after construction: the node was written.
    """

    wrote: bool | None = False

    next_action = (
        "Infrahub refused the write request under load and ran none of its mutations. Wait until Infrahub "
        "is less busy, or lower `write_concurrency` or `write_batch_size` in a new configuration version, "
        "then re-run `plan` and apply the new plan."
    )


def _render_key(key: Mapping[str, Any]) -> str:
    """A create key as `component=value` pairs, in the order the key lists them."""
    return ", ".join(f"{component}={value}" for component, value in key.items())


class CreateKeyAmbiguousError(PlanArtifactError):
    """A resume found several nodes that hold the key of one of its creates (spec 039, research R10).

    The resume cannot tell which node the stopped execution wrote, so it refuses the create
    before any write.
    """

    wrote = False

    next_action = (
        "Remove the duplicate nodes in Infrahub, or re-run `plan` for this sync, then review and apply the new plan."
    )

    def __init__(self, *, kind: str, key: Mapping[str, Any], count: int, next_action: str | None = None) -> None:
        message = (
            f"The resume found {count} nodes of kind {kind} with the key {_render_key(key)}, so it cannot "
            "tell which one to update. This operation wrote nothing."
        )
        super().__init__(message, next_action=next_action)
        self.kind = kind
        self.key = dict(key)
        self.count = count


class CreateKeyUnfilterableError(PlanArtifactError):
    """A resume cannot read whether the node of one of its creates exists (spec 039, research R10).

    A component of the create's key cannot be expressed as a filter, has no value, or names a
    peer that resolves to no node. The resume never reads that as "no node", which would send
    a second create, so it refuses the create before any write.
    """

    wrote = False

    next_action = "Re-run `plan` for this sync, then review and apply the new plan."

    def __init__(self, *, kind: str, component: str, next_action: str | None = None) -> None:
        message = (
            f"The resume cannot check whether a node of kind {kind} exists: the key component {component} "
            "cannot be used as a filter. This operation wrote nothing."
        )
        super().__init__(message, next_action=next_action)
        self.kind = kind
        self.component = component


class CreateNodeExistsError(PlanArtifactError):
    """A resume found the node of one of its creates, written by someone else (spec 039, D13, research R10).

    The node's key values do not hold the run's source, so this import did not write it. A
    resume updates a found node only when this import wrote it; a first apply of the same plan
    stops on such a node too.
    """

    wrote = False

    next_action = "Re-run `plan` for this sync, then review and apply the new plan."

    def __init__(self, *, kind: str, key: Mapping[str, Any], node_id: str, next_action: str | None = None) -> None:
        message = (
            f"The node {node_id} of kind {kind} with the key {_render_key(key)} exists in Infrahub and was "
            "not written by this import. A new plan records it as an update. This operation wrote nothing."
        )
        super().__init__(message, next_action=next_action)
        self.kind = kind
        self.key = dict(key)
        self.node_id = node_id


class NullRelationshipValueError(PlanArtifactError):
    """A planned payload carries null for a mandatory cardinality-one relationship."""

    # Raised before the SDK write on the planned-write surface, so no mutation was
    # attempted for the operation it refuses (S6).
    wrote = False

    next_action = (
        "Correct the mapping so the mandatory relationship resolves to a peer identity, then re-run "
        "`plan` and apply the new plan."
    )


class NotInSourcePeerInPlanError(PlanArtifactError):
    """An operation about to be written still names a peer that the source does not return.

    Plan derivation names such a peer with a placeholder (`SourcePeerUnresolvedError`'s absent
    arm, spec 007 research R5), and the selection step of the problem pass removes every
    placeholder. One that reaches the writer means the selection step did not run, so the
    plan is refused before any file is written: a placeholder must never be applied as a
    destination identity.
    """

    wrote = False

    next_action = (
        "Re-run `plan`. If the refusal repeats, report it: the plan could not leave out a "
        "reference to a peer the source does not return."
    )


class PlanVerificationError(PlanArtifactError):
    """One or more pre-apply checks failed, so the apply is refused.

    `checks` names the pre-write checks the refusal failed on, in the order they were
    evaluated, so `verify` and `apply` can report the same check by name. It is empty for a
    refusal that names no check, such as a reviewed checksum the artifact does not hash to.
    """

    next_action = "Address each failed check named above; every failure carries its own next action."
    checks: tuple[CheckName, ...] = ()

    def __init__(
        self,
        message: str,
        *,
        next_action: str | None = None,
        wrote: bool | None = None,
        checks: Sequence[CheckName] = (),
    ) -> None:
        super().__init__(message, next_action=next_action, wrote=wrote)
        if checks:
            self.checks = tuple(checks)


class PlanSchemaChangedError(PlanArtifactError):
    """The destination no longer declares the schema semantics the plan was computed against.

    Raised before the apply path constructs a write-capable destination or reads a source,
    so nothing is written and the artifact is untouched. The condition is inequality of the
    consumed-semantics fingerprint alone, which is why the remedy is the same for every
    change that can reach it: the plan a human reviewed no longer means what it meant.
    Destination growth the configuration does not consume leaves the fingerprint unchanged
    and never reaches this class.
    """

    # The text the CLI prints as the failed apply's `hint:`.
    next_action = SCHEMA_CHANGED_NEXT_ACTION


class ReviewedPayloadFieldMissingError(PlanArtifactError):
    """The live schema or SDK payload omits a reviewed direct field."""

    wrote = False
    next_action = "Create a new plan against the current destination schema and review it before applying."


class PlanLineageMissingError(PlanArtifactError):
    """The saved plan records no import account, so an apply cannot compare its own (FR-012).

    A plan made before the import account was recorded. Raised before the first write.
    """

    wrote = False
    next_action = (
        "Create a new plan for this configuration and review it: the new plan records the import account "
        "that apply compares with."
    )


class ImportAccountMismatchError(PlanArtifactError):
    """The apply's import account is not the account the saved plan recorded (FR-012).

    Raised before the first write. The message names both accounts.
    """

    wrote = False
    next_action = (
        "Apply with a token of the account the plan recorded, or create a new plan with this token and review it."
    )


class NamedLineageNodeNotFoundError(LookupError):
    """The node a `source` or `owner` setting names does not exist in the destination (FR-004, FR-011).

    Raised at the start of a plan, before the source system is read, and at the start of an
    apply, before any write. The message names the setting, the kind and the name, and is the
    same in both, so an apply records the cause a plan would have recorded. When the
    destination schema has no such kind, the message says so as well.

    A `LookupError` rather than a `PlanArtifactError`: the refusal is about the destination's
    content, not about a plan artifact. It still carries `message` and `next_action`, which the
    service records for the operator as it does for the import account refusals above.
    """

    wrote = False

    def __init__(self, *, setting: str, kind: str, name: str, kind_missing: bool = False) -> None:
        self.setting = setting
        self.kind = kind
        self.name = name
        self.message = f"The setting `{setting}` names `{kind}` `{name}`, which does not exist."
        if kind_missing:
            self.message += f" The destination schema has no kind `{kind}`."
        self.next_action = (
            f"Create `{kind}` `{name}` in the destination, or change the setting `{setting}` to name a node "
            "that exists and create a new plan."
        )
        super().__init__(self.message)


class InfrahubLineageSettingsError(ValueError):
    """The destination's `source`, `owner` or `protect` setting is refused.

    Registration refuses the same settings, so a run raises this only for a configuration version
    that was registered before the rule it breaks. It is raised when the destination adapter is
    built, before any read of the source system and before any node is written. A scheduled run with
    branch review has created its branch by then. The message lists one refusal for each setting and
    names the setting.
    """

    wrote = False
    next_action = (
        "Correct the setting in the sync configuration, add it as a new version of the configuration, "
        "and create a new plan."
    )

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


# The refusals a run records with their message and next action, not only their class name: each
# message is written by this repository and names only settings, kinds, node names, account names
# and ids, never a token or a server response (FR-011, FR-012).
LINEAGE_REFUSALS: tuple[type[PlanArtifactError | NamedLineageNodeNotFoundError | InfrahubLineageSettingsError], ...] = (
    PlanLineageMissingError,
    ImportAccountMismatchError,
    NamedLineageNodeNotFoundError,
    InfrahubLineageSettingsError,
)


def failed_checks(exc: BaseException) -> tuple[CheckName, ...]:
    """The pre-write checks a refusal failed on, by name, or `()` when it names none.

    Follows the explicit `raise ... from` links only, so a refusal wrapped by a caller still
    names its check. `verify` records these names, and the parity test compares them with
    the ones `apply` fails on.
    """
    link: BaseException | None = exc
    while link is not None:
        if isinstance(link, PlanVerificationError) and link.checks:
            return link.checks
        if isinstance(link, (PlanFormatVersionError, PlanFormatApplyUnsupportedError)):
            return ("format_version",)
        if isinstance(link, PlanSchemaChangedError):
            return ("destination_schema",)
        if isinstance(link, ReviewedPayloadFieldMissingError):
            return ("planned_fields",)
        if isinstance(link, LINEAGE_REFUSALS):
            return ("lineage",)
        link = link.__cause__
    return ()


class OperationApplyFailedError(PlanArtifactError):
    """The destination rejected an operation, or transport failed while applying it (AD027).

    Carries the **partial** apply record — every operation applied before this one, every
    delete skipped before it, and this operation's own identifier under `failed_operation` —
    because the CLI is the single writer of the run record (AD069) and cannot record what it
    was never handed.

    Nothing is rolled back, and the failing operation may have changed the destination too: a
    remote mutation can commit before its response — or the transport carrying it — fails, and
    the engine learns only that the call raised. That is what `may_have_partially_written`
    marks.
    """

    next_action = (
        "Nothing was rolled back: the operations applied before this one stay written, and this one "
        "may have written part of its own change. Resolve the underlying error at the destination, "
        "then re-run `plan` and apply the new plan — re-applying an operation that already succeeded, "
        "in whole or in part, converges rather than duplicating."
    )

    # The destination refused this operation because of an object it already holds — a
    # uniqueness constraint. Re-applying proposes the same create and is refused identically,
    # so "re-applying converges it" is advice that loops. The remedy is a fresh plan derived
    # against the destination as it now is.
    UNIQUENESS_NEXT_ACTION = (
        "Nothing was rolled back: the operations applied before this one stay written. The destination "
        "already holds an object this one conflicts with, so re-applying the same plan is refused the "
        "same way — reconcile that object, or re-run `plan` to derive a plan against the destination as "
        "it now is, and apply that."
    )

    # The same advice for an operation the record proves wrote nothing. Sending an operator
    # to reconcile a destination this operation never touched is the failure S6 exists to
    # remove, and the wording is half of what they act on.
    NOT_WRITTEN_NEXT_ACTION = (
        "Nothing was rolled back and this operation wrote nothing: the operations applied before it "
        "stay written, and the destination is otherwise as it was. Resolve the underlying error, then "
        "re-run `plan` and apply the new plan."
    )

    def __init__(self, message: str, *, apply_record: ApplyRecord, next_action: str | None = None) -> None:
        effective = next_action
        # Read from the whole record: with groups (spec 039), the named operation can be proven not
        # written while another refused or unconfirmed operation may have written.
        if effective is None and not apply_record.may_have_partially_written:
            effective = self.NOT_WRITTEN_NEXT_ACTION
        super().__init__(message, next_action=effective)
        self.apply_record = apply_record


class ApplyRecordInvariantError(PlanArtifactError):
    """A completed apply's record does not account for every operation in the plan (AD062).

    The knowability invariant DBR-016 protects: on a **completed** apply the applied and
    skipped-delete identifiers together are exactly the plan's identifier set, and their
    counts sum to `operations_count`. A violation means the record cannot be compared
    against what was reviewed, which is the difference between a disclosed skip and a
    silent one — so it is raised rather than asserted, and only after the loop, since a
    partial apply breaks both clauses by construction.

    Carries the record it is complaining about, for the same reason
    `OperationApplyFailedError` carries its partial one: this is raised *after* every
    non-delete operation was written, so recording an empty record against it would tell an
    operator that a run which wrote everything applied nothing — and invite a re-apply
    against a populated destination.
    """

    next_action = (
        "Do not re-apply this run before checking the destination: the apply reported a set of "
        "operations that does not match the plan it read. Report the run identifier and this message, "
        "then re-run `plan` to rebuild the plan."
    )

    def __init__(self, message: str, *, apply_record: ApplyRecord, next_action: str | None = None) -> None:
        super().__init__(message, next_action=next_action)
        self.apply_record = apply_record


class UnformableDestinationIdentityError(PlanArtifactError):
    """No destination identity could be formed for an operation while deriving the plan (AD071)."""

    next_action = (
        "Add the missing attribute to that kind's `identifiers` in the schema mapping, or drop the "
        "kind from the mapping."
    )


class UnwalkedDiffChildrenError(PlanArtifactError):
    """A comparison element carries child elements, which plan derivation does not walk.

    Derivation walks `diff.children` one level deep, exactly as `Potenda._diff_to_rows` does.
    No model this repository generates declares `_children`, so no comparison it produces
    nests — but a custom adapter whose models do would have every child change dropped from
    the plan silently, which is an incomplete plan presented as a complete one (FR-001).

    So the condition is refused rather than warned about, on the same reasoning as AD047:
    a derivation that degrades to warn-and-drop emits an artifact whose reviewer cannot see
    what is missing from it. Recursing into children is not supported; the
    guard names the limitation at the one place where it would otherwise be invisible.
    """

    next_action = (
        "Plan derivation does not descend into child objects: remove `_children` from "
        "that model, or synchronize the child kinds as top-level kinds of their own."
    )


class SourcePeerUnresolvedError(PlanArtifactError):
    """A relationship peer could not be resolved against the loaded source store (AD071, AD082).

    Two conditions reach this class and their remedies differ, so each arm carries its
    own next action: **absent** — the peer is in none of the candidate kinds' buckets;
    **ambiguous** — the bounded kind probe found it in more than one, so its kind cannot
    be established. Use `absent()` / `ambiguous()` rather than the bare constructor, so
    the operator is routed at the condition they actually have.

    A reference that a source adapter marked as a peer the source does not return
    (`infrahub_sync.not_in_source_placeholder`) does not reach the absent arm: derivation
    names it with a placeholder pair, which the problem pass resolves into the plan problem
    `peer_not_found_in_source` and removes from the plan (spec 007 research R5).
    """

    ABSENT_NEXT_ACTION = (
        "Add the peer's kind to the configuration so it is loaded, or remove the relationship from the schema mapping."
    )
    AMBIGUOUS_NEXT_ACTION = (
        "Disambiguate the field's `reference` across the schema-mapping entries that declare the "
        "owning kind, so exactly one candidate kind remains."
    )

    next_action = ABSENT_NEXT_ACTION

    @classmethod
    def absent(cls, message: str) -> SourcePeerUnresolvedError:
        """Build the arm for a peer absent from every candidate kind's store bucket."""
        return cls(message, next_action=cls.ABSENT_NEXT_ACTION)

    @classmethod
    def ambiguous(cls, message: str) -> SourcePeerUnresolvedError:
        """Build the arm for a peer whose unique-id resolved in more than one candidate bucket."""
        return cls(message, next_action=cls.AMBIGUOUS_NEXT_ACTION)
