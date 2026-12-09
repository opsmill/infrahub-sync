// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import type { Plan } from "#/api/types";

import { LedgerDiff } from "./LedgerDiff";
import { prepareViews } from "./views";

afterEach(cleanup);

// Item 7 (product owner, 2026-12-09): a plan records the value the destination held when it was made
// for each field an update changes, so the changes view shows it instead of "not in the plan".
const update = {
  operation_id: "op_0123456789abcdef",
  action: "update",
  kind: "InfraAutonomousSystem",
  identity: { asn: 64496 },
  destination_id: "11",
  tier: 0,
  payload: { asn: 64496, name: "Example", description: "Sync live test AS 64496" },
  relationships: [
    {
      field: "communities",
      peer_kind: "InfraBGPCommunity",
      cardinality: "many",
      peers: [{ name: "blackhole" }, { name: "graceful-shutdown" }],
    },
  ],
};

const record = (field: string, fieldType: string, held?: unknown) => ({
  operation_id: update.operation_id,
  field,
  field_type: fieldType,
  updated_by: null,
  updated_at: null,
  ...(held === undefined ? {} : { destination_held: { value: held } }),
});

async function show(lastChanges: unknown[], done = false) {
  const plan = { operations: [update], last_changes: lastChanges } as unknown as Plan;
  const [view] = await prepareViews(plan);
  return render(<LedgerDiff view={view} ctx={{ done, recorded: true }} />);
}

it("shows the attribute value the destination held when planned and diffs it word by word", async () => {
  const { container } = await show([
    record("description", "attribute", "Pre-existing on the demo before the run"),
  ]);

  expect(screen.getByText("When planned")).toBeTruthy();
  expect(screen.queryByText("not in the plan")).toBeNull();
  // Only "Set by" reads "not recorded": this record names no author.
  expect(screen.getAllByText("not recorded")).toHaveLength(1);
  expect(screen.queryByText(/was not recorded when this plan was made/)).toBeNull();
  const removed = [...container.querySelectorAll("del")].map((d) => d.textContent);
  const added = [...container.querySelectorAll("ins")].map((i) => i.textContent);
  expect(removed.join(" ")).toContain("Pre-existing");
  expect(added.join(" ")).toContain("Sync");
  expect(container.textContent).toContain("on the demo before the run");
});

it("shows the peers the destination held, with the removed and the added ones marked", async () => {
  await show([
    record("communities", "relationship", [{ name: "blackhole" }, { name: "no-export" }]),
  ]);

  expect(screen.getByText("no-export").parentElement?.textContent).toContain("Removed:");
  expect(screen.getByText("graceful-shutdown").parentElement?.textContent).toContain("Added:");
  expect(screen.getAllByText("blackhole")).toHaveLength(2);
});

it("names the columns Before and After once the run is applied", async () => {
  await show([record("description", "attribute", "old text")], true);

  expect(screen.getByText("Before")).toBeTruthy();
  expect(screen.getByText("After")).toBeTruthy();
});

it("keeps a note for an older plan that records no value the destination held", async () => {
  await show([record("description", "attribute")]);

  expect(
    screen.getByText(
      "The value the destination held was not recorded when this plan was made, so only the planned value is shown."
    )
  ).toBeTruthy();
  // The value cell and "Set by".
  expect(screen.getAllByText("not recorded")).toHaveLength(2);
});

it("lists every field of an update whose plan does not record which fields change", async () => {
  await show([]);

  expect(screen.getByText("This plan does not record which of the 4 fields change")).toBeTruthy();
  expect(screen.queryByText(/^Changes \d+ of/)).toBeNull();
  expect(screen.queryByRole("button", { name: /unchanged/ })).toBeNull();
  expect(screen.getByText(/was not recorded when this plan was made/)).toBeTruthy();
  for (const field of ["asn", "name", "description", "communities"])
    expect(screen.getByText(field)).toBeTruthy();
  expect(screen.getByText("Sync live test AS 64496")).toBeTruthy();
});

it("keeps the count of changed fields and the unchanged ones apart when the plan records them", async () => {
  await show([record("description", "attribute", "Before")]);

  expect(screen.getByText("Changes 1 of 4 fields")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Show 3 unchanged fields" })).toBeTruthy();
  expect(screen.queryByText(/does not record which/)).toBeNull();
});

it("shows hidden for a secret field whose value the plan never records", async () => {
  const plan = {
    operations: [update],
    last_changes: [
      {
        operation_id: update.operation_id,
        field: "description",
        field_type: "attribute",
        updated_by: null,
        updated_at: null,
        destination_held: { hidden: true },
      },
    ],
  } as unknown as Plan;
  const [view] = await prepareViews(plan);

  const { container } = render(<LedgerDiff view={view} ctx={{ done: false, recorded: true }} />);

  expect(screen.getByText("hidden")).toBeTruthy();
  expect(screen.queryByText(/was not recorded when this plan was made/)).toBeNull();
  expect(container.querySelectorAll("del")).toHaveLength(0);
  expect(container.textContent).toContain("Sync live test AS 64496");
});
