import type {
  ChangeScheduleRequest,
  CreateScheduleRequest,
  Principal,
  Schedule,
} from "#/api/types";

/* ---------- operation and permissions ---------- */

/** What each run of a schedule does: create a saved plan only, or plan and write. */
export type ScheduleOperation = Schedule["operation"];

export const SCHEDULE_OPERATIONS: readonly ScheduleOperation[] = ["plan", "sync"];

export function operationLabel(operation: string): string {
  if (operation === "plan") return "Plan only";
  if (operation === "sync") return "Plan and write";
  return operation;
}

/**
 * The role that manages and starts schedules of this operation (`_ROLE_PERMISSIONS` in
 * infrahub_sync/account_roles.py): Planner for plan schedules, Applier for write schedules.
 */
export function operationRole(operation: string): "Planner" | "Applier" {
  return operation === "plan" ? "Planner" : "Applier";
}

/** "Planner or an administrator", as the Sync API words a role requirement. */
export const roleRequirement = (operation: string) =>
  `${operationRole(operation)} or an administrator`;

const MANAGE_PERMISSION = {
  plan: "manage-plan-schedules",
  sync: "manage-write-schedules",
} as const;

const READ_PERMISSION = {
  plan: "read-plan-schedules",
  sync: "read-write-schedules",
} as const;

const permitted = (me: Principal | undefined, permission: string) =>
  me?.permissions?.some((p) => p === permission) === true;

/**
 * Whether the account may create, change, pause, resume, delete and take over schedules of this
 * operation. A change of operation needs the permission for both operations (FR-08).
 */
export function canManageSchedules(me: Principal | undefined, operation: string): boolean {
  return permitted(me, operation === "plan" ? MANAGE_PERMISSION.plan : MANAGE_PERMISSION.sync);
}

/** The operations whose schedules the account may create. */
export function manageableOperations(me: Principal | undefined): ScheduleOperation[] {
  return SCHEDULE_OPERATIONS.filter((op) => canManageSchedules(me, op));
}

/** Whether the account may read the schedules of at least one operation. */
export function canReadSchedules(me: Principal | undefined): boolean {
  return permitted(me, READ_PERMISSION.plan) || permitted(me, READ_PERMISSION.sync);
}

export type ScheduleAction = "change" | "pause" | "resume" | "delete" | "take-over";

export interface ActionAccess {
  /** The page offers the action at all. */
  shown: boolean;
  /** The action can be used; when shown and not available, `unavailableReason` says why. */
  available: boolean;
  unavailableReason?: string;
}

/**
 * What the signed-in account can do with a schedule. The Sync API lets every account that holds
 * the permission to manage schedules of the schedule's operation act on it, owner or not
 * (`_managed_schedule` in infrahub_sync/service/schedules.py). An account without it sees the
 * schedule read-only: no action is shown. While `me` is undefined (`GET /me` has not answered),
 * every action the state allows except take-over is shown, and the Sync API decides. Take-over is
 * shown to an account that may manage the schedule and does not own it.
 */
export function scheduleActions(
  me: Principal | undefined,
  schedule: Schedule
): Record<ScheduleAction, ActionAccess> {
  const live = schedule.state !== "deleted";
  const mayAct = me === undefined || canManageSchedules(me, schedule.operation);
  const action = (shown: boolean): ActionAccess =>
    shown && mayAct ? { shown: true, available: true } : { shown: false, available: false };
  // The Sync API answers `GET /me` and the schedule with account names, so they compare.
  const takeOver = live && me !== undefined && mayAct && me.actor !== schedule.owner;
  return {
    change: action(live),
    pause: action(schedule.state === "active"),
    resume: action(schedule.state === "paused" || schedule.state === "stopped"),
    delete: action(live),
    "take-over": { shown: takeOver, available: takeOver },
  };
}

/* ---------- state and stop reason ---------- */

/** Set in `MAX_CONSECUTIVE_FAILURES` (infrahub_sync/product_store/models.py): a schedule stops after this many. */
export const MAX_CONSECUTIVE_FAILURES = 5;

/** What a stop reason means; an unknown reason is returned as given. */
export function stopReasonText(reason: string, failures = MAX_CONSECUTIVE_FAILURES): string {
  switch (reason) {
    case "owner-not-found":
      return "The account that owns this schedule is disabled or deleted.";
    case "approval-required":
      return "This schedule writes to the default branch, and this Sync API requires an approved plan before every write to the default branch.";
    case "repeated-failures":
      return `${failures} runs in a row failed, were interrupted or ended with an unknown outcome.`;
    case "permission-lost":
      return "The account responsible for this schedule no longer holds the role its runs need.";
    default:
      return reason;
  }
}

/**
 * Why this schedule is paused or stopped, naming the account responsible for its starts (the
 * name the Sync API returns as `owner`) and, for a lost permission, the role its runs need.
 */
export function stateReasonText(schedule: Schedule): string {
  const reason = schedule.state_reason;
  if (!reason) return "";
  switch (reason) {
    case "owner-not-found":
      return `The account that owns this schedule, ${schedule.owner}, is disabled or deleted.`;
    case "permission-lost":
      return `${schedule.owner} no longer holds the ${operationRole(schedule.operation)} role, which this ${schedule.operation === "plan" ? "plan" : "write"} schedule needs. The schedule was paused before its next start, and that start did not run.`;
    default:
      return stopReasonText(reason, schedule.consecutive_failures);
  }
}

/** What re-enables a schedule under another account, and who can do it. */
export function reEnableText(schedule: Schedule): string {
  return `An account with ${roleRequirement(schedule.operation)} reviews the schedule and takes it over. Its next starts then run under that account.`;
}

/** A step the state panel offers: an action on the schedule, or the schedule's runs. */
export type PanelOffer = "resume" | "take-over" | "change" | "runs";

export interface StateView {
  /** The text of the state badge. */
  label: string;
  panel?: {
    text: string;
    /** What the person can do about it. */
    action?: string;
    offers: PanelOffer[];
  };
}

/** The badge and the explanation panel of a schedule's state (data-model "State and stop reason"). */
export function stateView(schedule: Schedule): StateView {
  switch (schedule.state) {
    case "active":
      return { label: "Active" };
    case "paused":
      if (schedule.state_reason === "permission-lost") {
        return {
          label: "Paused",
          panel: {
            text: stateReasonText(schedule),
            action: reEnableText(schedule),
            offers: ["take-over"],
          },
        };
      }
      return {
        label: "Paused",
        panel: { text: "This schedule starts no run until it is resumed.", offers: ["resume"] },
      };
    case "deleted":
      return {
        label: "Deleted",
        panel: { text: "This schedule was deleted. Its runs are kept.", offers: [] },
      };
    case "stopped":
      return { label: "Stopped", panel: stoppedPanel(schedule) };
    default:
      return { label: schedule.state };
  }
}

function stoppedPanel(schedule: Schedule): StateView["panel"] {
  const reason = schedule.state_reason;
  if (!reason) return undefined;
  const text = stateReasonText(schedule);
  switch (reason) {
    case "owner-not-found":
      return {
        text,
        action: `An account with ${roleRequirement(schedule.operation)} takes the schedule over, or an administrator enables the owner's account and the schedule is resumed. A deleted account cannot be enabled again.`,
        offers: ["take-over"],
      };
    case "approval-required":
      return {
        text,
        action: "Change the write target to branch review. The schedule is then active again.",
        offers: ["change"],
      };
    case "repeated-failures":
      return {
        text,
        action: "Check the last runs of the schedule, then resume it.",
        offers: ["runs", "resume"],
      };
    default:
      return { text, offers: [] };
  }
}

/* ---------- labels ---------- */

export type WriteTarget = CreateScheduleRequest["write_target"];

/**
 * The body of `POST /schedules`. The generated type marks the write settings required because they
 * have defaults; the Sync API reads an absent one as its default for a sync schedule, and refuses
 * one that is present for a plan schedule.
 */
export type ScheduleCreateBody = Omit<
  CreateScheduleRequest,
  "write_target" | "write_when_left_out"
> &
  Partial<Pick<CreateScheduleRequest, "write_target" | "write_when_left_out">>;
export type OverlapPolicy = CreateScheduleRequest["overlap_policy"];

export function writeTargetLabel(target: string): string {
  if (target === "branch-review") return "Branch review";
  if (target === "default-branch") return "Default branch";
  return target;
}

/** What a start does while a run of the configuration is in progress. */
export function overlapPolicyLabel(policy: string): string {
  if (policy === "reject") return "Skip the start";
  if (policy === "queue") return "Wait for it";
  return policy;
}

const LATE_UNITS: [number, string][] = [
  [86_400, "day"],
  [3_600, "hour"],
  [60, "minute"],
  [1, "second"],
];

/** "Not set", "1 hour", "1 hour 30 minutes", "2 days". */
export function lateStartLabel(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "Not set";
  if (seconds === 0) return "0 seconds";
  const parts: string[] = [];
  let rest = seconds;
  for (const [size, unit] of LATE_UNITS) {
    const n = Math.floor(rest / size);
    if (n > 0) parts.push(`${n} ${unit}${n === 1 ? "" : "s"}`);
    rest -= n * size;
  }
  return parts.join(" ");
}

/* ---------- form values and requests ---------- */

/** The fields of the create and change forms that a change can send. */
export interface ScheduleFormValues {
  registry_version: number;
  cron: string;
  timezone: string;
  operation: ScheduleOperation;
  /**
   * `string`, as the resource types it; narrowed when a request is built. `null` for a plan
   * schedule, and in the form after a change to "Plan and write" until a target is chosen.
   */
  write_target: string | null;
  write_when_left_out: boolean;
  overlap_policy: string;
  start_late_by_at_most_seconds: number | null;
}

const FORM_FIELDS = [
  "registry_version",
  "cron",
  "timezone",
  "operation",
  "write_target",
  "write_when_left_out",
  "overlap_policy",
  "start_late_by_at_most_seconds",
] as const satisfies readonly (keyof ScheduleFormValues)[];

export function formValuesOf(schedule: Schedule): ScheduleFormValues {
  return {
    registry_version: schedule.registry_version,
    cron: schedule.cron,
    timezone: schedule.timezone,
    operation: schedule.operation,
    write_target: schedule.write_target,
    write_when_left_out: schedule.write_when_left_out,
    overlap_policy: schedule.overlap_policy,
    start_late_by_at_most_seconds: schedule.start_late_by_at_most_seconds ?? null,
  };
}

// The Sync API only stores these values; a value it does not know is refused on save.
const asWriteTarget = (value: string) => value as WriteTarget;
const asOverlapPolicy = (value: string) => value as OverlapPolicy;

/** The values the change form holds while the person edits them: the cadence can be incomplete. */
export type EnteredScheduleValues = Omit<ScheduleFormValues, "cron"> & { cron: string | null };

/** The settings that only a schedule that plans and writes has. */
const WRITE_FIELDS = new Set<keyof ScheduleFormValues>(["write_target", "write_when_left_out"]);

/**
 * The fields whose entered value differs from the value the change form opened with: the fields
 * a save sends (FR-018). An incomplete cadence (`null`) counts as changed. A custom expression is
 * compared trimmed, so spaces alone are not a change. The Sync API reads `null` as "not
 * changed", so a cleared late-start limit cannot be sent and is not counted. A plan schedule has
 * no write settings, and the Sync API refuses a plan request that names one, so with "Plan only"
 * entered they are never counted.
 */
export function changedFields(
  opening: ScheduleFormValues,
  entered: EnteredScheduleValues
): (keyof ScheduleFormValues)[] {
  return FORM_FIELDS.filter((field) => {
    if (entered.operation === "plan" && WRITE_FIELDS.has(field)) return false;
    if (field === "cron")
      return entered.cron === null || entered.cron.trim() !== opening.cron.trim();
    const value = entered[field];
    return value !== null && value !== opening[field];
  });
}

/**
 * The change request: only the fields whose value differs from the values the form opened with,
 * plus the reason when not empty; `null` when no field differs (FR-018). It is never computed
 * against a later read of the schedule, so a field another person changed meanwhile is not sent
 * back with its old value.
 */
export function changeRequest(
  opening: ScheduleFormValues,
  form: ScheduleFormValues,
  reason: string
): ChangeScheduleRequest | null {
  const request: ChangeScheduleRequest = {};
  for (const field of changedFields(opening, form)) {
    switch (field) {
      case "operation":
        request.operation = form.operation;
        break;
      case "write_target":
        if (form.write_target !== null) request.write_target = asWriteTarget(form.write_target);
        break;
      case "overlap_policy":
        request.overlap_policy = asOverlapPolicy(form.overlap_policy);
        break;
      case "registry_version":
        request.registry_version = form.registry_version;
        break;
      case "cron":
        // A custom expression is sent trimmed, as on create.
        request.cron = form.cron.trim();
        break;
      case "timezone":
        request.timezone = form.timezone;
        break;
      case "write_when_left_out":
        request.write_when_left_out = form.write_when_left_out;
        break;
      case "start_late_by_at_most_seconds":
        request.start_late_by_at_most_seconds = form.start_late_by_at_most_seconds;
        break;
    }
  }
  if (Object.keys(request).length === 0) return null;
  const trimmed = reason.trim();
  if (trimmed) request.reason = trimmed;
  return request;
}

/**
 * The create request. A plan schedule's request names no write setting, because the Sync API
 * refuses a plan request that names one (`schedule-plan-write-settings`).
 */
export function createRequest(
  form: ScheduleFormValues,
  name: string,
  configId: string,
  reason: string
): ScheduleCreateBody {
  const request: ScheduleCreateBody = {
    name: name.trim(),
    config_id: configId,
    registry_version: form.registry_version,
    cron: form.cron.trim(),
    timezone: form.timezone,
    operation: form.operation,
    overlap_policy: asOverlapPolicy(form.overlap_policy),
    start_late_by_at_most_seconds: form.start_late_by_at_most_seconds,
  };
  if (form.operation === "sync") {
    request.write_target = asWriteTarget(form.write_target ?? "branch-review");
    request.write_when_left_out = form.write_when_left_out;
  }
  const trimmed = reason.trim();
  if (trimmed) request.reason = trimmed;
  return request;
}

/** Whether a later read of the schedule differs from the values the form opened with. */
export function differsFromOpening(opening: ScheduleFormValues, schedule: Schedule): boolean {
  const current = formValuesOf(schedule);
  return FORM_FIELDS.some((field) => current[field] !== opening[field]);
}

/**
 * The review branch that stays open in Infrahub when the form moves the write target to the
 * default branch (spec User Story 5, scenario 6); `null` when the form makes no such change or no
 * review branch is open.
 */
export function branchKeptOpen(
  opening: ScheduleFormValues,
  writeTarget: string | null,
  schedule: Schedule
): string | null {
  if (writeTarget !== "default-branch" || opening.write_target === "default-branch") return null;
  return schedule.open_branch?.branch ?? null;
}

/* ---------- refusals mapped to a field ---------- */

export type ScheduleField = keyof ScheduleFormValues | "name" | "config_id";

const ERROR_FIELDS: Record<string, ScheduleField> = {
  "schedule-cron-invalid": "cron",
  "schedule-timezone-invalid": "timezone",
  "schedule-name-in-use": "name",
  "schedule-exists-for-configuration": "config_id",
  "approval-required-for-schedule": "write_target",
  "schedule-branch-declared": "write_target",
  "schedule-left-out-not-applicable": "write_when_left_out",
  "schedule-write-target-required": "write_target",
  "schedule-plan-write-settings": "operation",
  "configuration-version-not-found": "registry_version",
};

/** The form field a refusal belongs under; `null` for a refusal shown above the form's actions. */
export function scheduleErrorField(code: string): ScheduleField | null {
  return Object.hasOwn(ERROR_FIELDS, code) ? ERROR_FIELDS[code] : null;
}
