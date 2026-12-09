import { expect, it } from "vitest";

import type { Plan } from "#/api/types";

import { changedFields, prepareViews } from "./views";

// Live run 20261209T1341-0daa1070 (Peering Manager): an update of a destination outside Sync showed
// "Changes 0 of 7 fields". Its plan now lists each changed field with no author and no time.
const update = {
  operation_id: "op_0123456789abcdef",
  action: "update",
  kind: "InfraAutonomousSystem",
  identity: { asn: 64496 },
  destination_id: "11",
  tier: 0,
  payload: { asn: 64496, name: "Example", description: "Sync live test AS 64496" },
  relationships: [],
};

const planWith = (lastChanges: Plan["last_changes"]) =>
  ({ operations: [update], last_changes: lastChanges }) as unknown as Plan;

it("counts a field of an update as changed when its record names no author and no time", async () => {
  const [view] = await prepareViews(
    planWith([
      {
        operation_id: update.operation_id,
        field: "description",
        field_type: "attribute",
        updated_by: null,
        updated_at: null,
      },
    ])
  );

  expect(changedFields(view).map((f) => f.name)).toEqual(["description"]);
  expect(view.changes?.get("description")?.updated_by).toBeNull();
});

it("counts no changed field when the plan holds no last-change records", async () => {
  const [view] = await prepareViews(planWith(null));

  expect(changedFields(view)).toEqual([]);
});
