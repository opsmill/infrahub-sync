import { describe, expect, it } from "vitest";

import type { Principal, Schedule } from "#/api/types";

import {
  branchKeptOpen,
  changedFields,
  changeRequest,
  createRequest,
  differsFromOpening,
  formValuesOf,
  lateStartLabel,
  type ScheduleAction,
  scheduleActions,
  scheduleErrorField,
  stateView,
} from "./schedules";

function schedule(over: Partial<Schedule> = {}): Schedule {
  return {
    schedule_id: "s-1",
    name: "nightly",
    config_id: "c-1",
    registry_version: 3,
    cron: "0 2 * * *",
    timezone: "Europe/Paris",
    operation: "sync",
    write_target: "branch-review",
    write_when_left_out: false,
    overlap_policy: "reject",
    start_late_by_at_most_seconds: 3600,
    state: "active",
    owner: "alice",
    prefect_synced: true,
    consecutive_failures: 0,
    created_at: "2026-11-01T00:00:00Z",
    updated_at: "2026-11-01T00:00:00Z",
    ...over,
  };
}

const me = (
  actor: string,
  permissions: Principal["permissions"] = [],
  administrator = false
): Principal => ({
  actor,
  administrator,
  handoff_required_for: [],
  roles: [],
  permissions,
  approval_required: false,
  source_builds: true,
  prebuilt_installs: true,
});

const READ: Principal["permissions"] = ["read-plan-schedules", "read-write-schedules"];
const OWNER = me("alice", [...READ, "manage-write-schedules"]);
// Accounts with part of the schedule permissions, as an older Sync API can answer.
const WRITE_MANAGER = me("bob", [...READ, "manage-write-schedules"]);
const PLAN_MANAGER = me("carol", ["read-plan-schedules", "manage-plan-schedules"]);
const READER = me("dave", READ);
const ADMIN = me("root", [...READ, "manage-plan-schedules", "manage-write-schedules"], true);
const PLAN: Partial<Schedule> = { operation: "plan", write_target: null };

type Row = [string, Principal | undefined, Partial<Schedule>, ScheduleAction, boolean];

describe("scheduleActions", () => {
  it.each<Row>([
    ["owner may change", OWNER, {}, "change", true],
    ["owner may delete", OWNER, {}, "delete", true],
    ["owner may pause an active schedule", OWNER, {}, "pause", true],
    ["owner sees no take-over", OWNER, {}, "take-over", false],
    [
      "another account that manages write schedules may change one",
      WRITE_MANAGER,
      {},
      "change",
      true,
    ],
    [
      "another account that manages write schedules may take one over",
      WRITE_MANAGER,
      {},
      "take-over",
      true,
    ],
    ["administrator who is not owner may take over", ADMIN, {}, "take-over", true],
    [
      "administrator who is owner sees no take-over",
      me("alice", ADMIN.permissions, true),
      {},
      "take-over",
      false,
    ],
    ["reader sees no change", READER, {}, "change", false],
    ["reader sees no pause", READER, {}, "pause", false],
    ["reader sees no delete", READER, {}, "delete", false],
    ["reader sees no take-over", READER, {}, "take-over", false],
    ["reader sees no resume", READER, { state: "paused" }, "resume", false],
    ["plan schedule manager sees a write schedule read-only", PLAN_MANAGER, {}, "change", false],
    ["plan schedule manager may change a plan schedule", PLAN_MANAGER, PLAN, "change", true],
    ["plan schedule manager may take over a plan schedule", PLAN_MANAGER, PLAN, "take-over", true],
    ["write schedule manager sees a plan schedule read-only", WRITE_MANAGER, PLAN, "pause", false],
    ["me undefined: change shown", undefined, {}, "change", true],
    ["me undefined: no take-over", undefined, {}, "take-over", false],
    ["me undefined: pause shown when active", undefined, {}, "pause", true],
    ["me undefined: resume hidden when active", undefined, {}, "resume", false],
    ["deleted: no change", ADMIN, { state: "deleted" }, "change", false],
    ["deleted: no delete", OWNER, { state: "deleted" }, "delete", false],
    ["deleted: no take-over", ADMIN, { state: "deleted" }, "take-over", false],
    ["deleted: no resume", undefined, { state: "deleted" }, "resume", false],
    [
      "deleted owner: another account may take over",
      WRITE_MANAGER,
      { owner: "Deleted account 3f2a9c" },
      "take-over",
      true,
    ],
    ["pause hidden when paused", OWNER, { state: "paused" }, "pause", false],
    ["pause hidden when stopped", OWNER, { state: "stopped" }, "pause", false],
    ["resume when paused", OWNER, { state: "paused" }, "resume", true],
    ["resume when stopped", OWNER, { state: "stopped" }, "resume", true],
    ["resume hidden when active", OWNER, {}, "resume", false],
  ])("%s", (_name, account, over, action, shown) => {
    const access = scheduleActions(account, schedule(over))[action];
    expect(access.shown).toBe(shown);
    expect(access.available).toBe(shown);
    expect(access.unavailableReason).toBeUndefined();
  });
});

describe("stateView", () => {
  it.each([
    ["active", null, 0, { label: "Active" }],
    [
      "paused",
      null,
      0,
      {
        label: "Paused",
        panel: { text: "This schedule starts no run until it is resumed.", offers: ["resume"] },
      },
    ],
    [
      "stopped",
      "owner-not-found",
      0,
      {
        label: "Stopped",
        panel: {
          text: "The account that owns this schedule, alice, is disabled or deleted.",
          action:
            "Another account takes the schedule over, or an administrator enables the owner's account and the schedule is resumed. A deleted account cannot be enabled again.",
          offers: ["take-over"],
        },
      },
    ],
    [
      "stopped",
      "approval-required",
      0,
      {
        label: "Stopped",
        panel: {
          text: "This schedule writes to the default branch, and this Sync API requires an approved plan before every write to the default branch.",
          action: "Change the write target to branch review. The schedule is then active again.",
          offers: ["change"],
        },
      },
    ],
    [
      "stopped",
      "repeated-failures",
      6,
      {
        label: "Stopped",
        panel: {
          text: "6 runs in a row failed, were interrupted or ended with an unknown outcome.",
          action: "Check the last runs of the schedule, then resume it.",
          offers: ["runs", "resume"],
        },
      },
    ],
    ["stopped", "disk-full", 0, { label: "Stopped", panel: { text: "disk-full", offers: [] } }],
    ["stopped", null, 0, { label: "Stopped" }],
    [
      "deleted",
      "anything",
      0,
      {
        label: "Deleted",
        panel: { text: "This schedule was deleted. Its runs are kept.", offers: [] },
      },
    ],
    ["archived", "x", 0, { label: "archived" }],
  ])("%s / %s", (state, reason, failures, expected) => {
    expect(
      stateView(schedule({ state, state_reason: reason, consecutive_failures: failures }))
    ).toEqual(expected);
  });
});

describe("lateStartLabel", () => {
  it.each([
    [null, "Not set"],
    [3600, "1 hour"],
    [5400, "1 hour 30 minutes"],
    [1800, "30 minutes"],
    [172_800, "2 days"],
    [60, "1 minute"],
  ])("%s → %s", (seconds, label) => {
    expect(lateStartLabel(seconds)).toBe(label);
  });
});

describe("changeRequest", () => {
  const opening = formValuesOf(schedule());

  it.each([
    ["no change", {}, "", null],
    ["reason only", {}, "because", null],
    ["one field", { cron: "0 3 * * *" }, "", { cron: "0 3 * * *" }],
    ["a custom expression is sent trimmed", { cron: "  0 3 * * * " }, "", { cron: "0 3 * * *" }],
    ["spaces around the expression alone are no change", { cron: ` ${opening.cron} ` }, "", null],
    [
      "one field and a reason",
      { overlap_policy: "queue" },
      "  busy hours  ",
      { overlap_policy: "queue", reason: "busy hours" },
    ],
    [
      "clearing the late-start limit is not sent",
      { start_late_by_at_most_seconds: null },
      "",
      null,
    ],
  ])("%s", (_name, edit, reason, expected) => {
    expect(changeRequest(opening, { ...opening, ...edit }, reason)).toEqual(expected);
  });

  it("leaves out a field another person changed after the form opened", () => {
    const later = schedule({ timezone: "UTC" });
    const form = { ...formValuesOf(schedule()), cron: "0 4 * * *" };
    expect(differsFromOpening(opening, later)).toBe(true);
    expect(changeRequest(opening, form, "")).toEqual({ cron: "0 4 * * *" });
  });

  it("finds no difference in an unchanged read", () => {
    expect(differsFromOpening(opening, schedule())).toBe(false);
  });
});

describe("changeRequest between plan only and plan and write", () => {
  const sync = formValuesOf(
    schedule({ write_target: "default-branch", write_when_left_out: true })
  );
  const plan = formValuesOf(schedule({ operation: "plan", write_target: null }));

  it("sends only the operation for a change to plan only", () => {
    const form = {
      ...sync,
      operation: "plan" as const,
      write_target: null,
      write_when_left_out: false,
    };
    expect(changedFields(sync, form)).toEqual(["operation"]);
    expect(changeRequest(sync, form, "")).toEqual({ operation: "plan" });
  });

  it("sends the operation and the chosen write target for a change to plan and write", () => {
    const form = { ...plan, operation: "sync" as const, write_target: "branch-review" };
    expect(changeRequest(plan, form, "")).toEqual({
      operation: "sync",
      write_target: "branch-review",
    });
  });

  it("sends no write target while none is chosen", () => {
    const form = { ...plan, operation: "sync" as const, write_target: null };
    expect(changeRequest(plan, form, "")).toEqual({ operation: "sync" });
  });
});

describe("changedFields", () => {
  const opening = formValuesOf(schedule());

  it.each([
    ["no change", {}, []],
    [
      "the version and the cadence",
      { registry_version: 4, cron: "0 3 * * *" },
      ["registry_version", "cron"],
    ],
    ["an incomplete cadence counts as changed", { cron: null }, ["cron"]],
    ["spaces around the expression alone are no change", { cron: ` ${opening.cron} ` }, []],
    ["a cleared late-start limit is not counted", { start_late_by_at_most_seconds: null }, []],
    [
      "every setting",
      {
        timezone: "UTC",
        write_target: "default-branch",
        write_when_left_out: true,
        overlap_policy: "queue",
        start_late_by_at_most_seconds: 600,
      },
      [
        "timezone",
        "write_target",
        "write_when_left_out",
        "overlap_policy",
        "start_late_by_at_most_seconds",
      ],
    ],
  ] as const)("%s", (_name, edit, expected) => {
    expect(changedFields(opening, { ...opening, ...edit })).toEqual(expected);
  });

  it("names the fields the change request sends", () => {
    const form = { ...opening, registry_version: 4, overlap_policy: "queue" };
    expect(changedFields(opening, form)).toEqual(
      Object.keys(changeRequest(opening, form, "") ?? {})
    );
  });
});

describe("branchKeptOpen", () => {
  const open = { run_id: "r-1", branch: "sync-nightly-1" };
  const opening = formValuesOf(schedule());

  it.each([
    ["moved to the default branch with a branch open", "default-branch", open, "sync-nightly-1"],
    ["moved to the default branch with no branch open", "default-branch", null, null],
    ["kept on branch review", "branch-review", open, null],
  ] as const)("%s", (_name, target, branch, expected) => {
    expect(branchKeptOpen(opening, target, schedule({ open_branch: branch }))).toBe(expected);
  });

  it("states nothing when the schedule already wrote to the default branch", () => {
    const already = formValuesOf(schedule({ write_target: "default-branch" }));
    expect(branchKeptOpen(already, "default-branch", schedule({ open_branch: open }))).toBeNull();
  });
});

describe("createRequest", () => {
  it("sends the reason only when not empty", () => {
    const form = formValuesOf(schedule());
    expect(createRequest(form, " nightly ", "c-1", " ")).toEqual({
      name: "nightly",
      config_id: "c-1",
      registry_version: 3,
      cron: "0 2 * * *",
      timezone: "Europe/Paris",
      operation: "sync",
      write_target: "branch-review",
      write_when_left_out: false,
      overlap_policy: "reject",
      start_late_by_at_most_seconds: 3600,
    });
    expect(createRequest(form, "nightly", "c-1", "first").reason).toBe("first");
  });

  it("sends no write setting for a plan schedule", () => {
    const form = { ...formValuesOf(schedule()), operation: "plan" as const, write_target: null };
    const request = createRequest(form, "nightly", "c-1", "");
    expect(request.operation).toBe("plan");
    expect(Object.keys(request)).not.toContain("write_target");
    expect(Object.keys(request)).not.toContain("write_when_left_out");
  });
});

describe("scheduleErrorField", () => {
  it.each([
    ["schedule-cron-invalid", "cron"],
    ["schedule-timezone-invalid", "timezone"],
    ["schedule-name-in-use", "name"],
    ["schedule-exists-for-configuration", "config_id"],
    ["approval-required-for-schedule", "write_target"],
    ["schedule-branch-declared", "write_target"],
    ["schedule-left-out-not-applicable", "write_when_left_out"],
    ["configuration-version-not-found", "registry_version"],
    ["forbidden", null],
    ["toString", null],
  ])("%s → %s", (code, field) => {
    expect(scheduleErrorField(code)).toBe(field);
  });
});
