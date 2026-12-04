// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "#/api/types.generated";
import { RoleDialog } from "./RoleDialog";

const mutate = vi.hoisted(() => vi.fn());
vi.mock("#/api/actions", () => ({ useChangeRole: () => ({ mutate, isPending: false }) }));
afterEach(() => {
  cleanup();
  mutate.mockClear();
});

type Role = components["schemas"]["Role"];
it.each([
  { action: "grant", button: "Grant Planner", roles: [] as Role[] },
  { action: "revoke", button: "Revoke Planner", roles: ["planner"] as Role[] },
])("submits a single $action for the named account", ({ action, button, roles }) => {
  render(
    <RoleDialog
      onClose={vi.fn()}
      account={{
        name: "Alice",
        roles,
        administrator: false,
        disabled: false,
        environment_managed: false,
        created_at: "2026-12-01T10:00:00Z",
      }}
    />
  );
  fireEvent.change(screen.getByLabelText("Role"), { target: { value: "planner" } });
  fireEvent.click(screen.getByRole("button", { name: button }));
  expect(mutate).toHaveBeenCalledWith(
    {
      params: { path: { name: "Alice" }, header: { "Idempotency-Key": expect.any(String) } },
      body: { role: "planner", action },
    },
    expect.any(Object)
  );
});
