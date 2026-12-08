// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "#/api/types.generated";
import { RoleDialog } from "./RoleDialog";

const { mutate, announce } = vi.hoisted(() => ({ mutate: vi.fn(), announce: vi.fn() }));
vi.mock("#/components/announcer", () => ({ announce }));
vi.mock("#/api/actions", () => ({
  useChangeRole: () => ({ mutate, reset: vi.fn(), isPending: false }),
}));
afterEach(() => {
  cleanup();
  mutate.mockClear();
});

const principal = {
  actor: "Jo",
  administrator: true,
  roles: [],
  permissions: [],
  approval_required: false,
  source_builds: false,
  prebuilt_installs: false,
  handoff_required_for: [],
};

type Role = components["schemas"]["Role"];
it.each([
  { action: "grant", button: "Grant Adapter Manager", roles: [] as Role[] },
  { action: "revoke", button: "Revoke Adapter Manager", roles: ["adapter-manager"] as Role[] },
])("submits a single $action for the named account", ({ action, button, roles }) => {
  render(
    <RoleDialog
      requester={principal}
      onClose={vi.fn()}
      account={{
        name: "Alice",
        roles,
        handoff_required_for: [],
        administrator: false,
        disabled: false,
        environment_managed: false,
        created_at: "2026-12-01T10:00:00Z",
      }}
    />
  );
  fireEvent.change(screen.getByLabelText("Role"), { target: { value: "adapter-manager" } });
  fireEvent.click(screen.getByRole("button", { name: button }));
  expect(mutate).toHaveBeenCalledWith(
    {
      params: { path: { name: "Alice" }, header: { "Idempotency-Key": expect.any(String) } },
      body: { role: "adapter-manager", action },
    },
    expect.any(Object)
  );
});

it("reuses the submission key and reports a pending grant separately from assigned roles", () => {
  render(
    <RoleDialog
      requester={{ ...principal, administrator: false }}
      account={{
        name: "Alice",
        roles: [],
        handoff_required_for: [],
        administrator: false,
        disabled: false,
        environment_managed: false,
        created_at: "2026-12-01T10:00:00Z",
      }}
      onClose={vi.fn()}
    />
  );
  const button = screen.getByRole("button", { name: "Request grant of Configuration Manager" });
  fireEvent.click(button);
  fireEvent.click(button);
  const [[request, callbacks], [duplicate]] = mutate.mock.calls;
  expect(duplicate.params.header["Idempotency-Key"]).toBe(request.params.header["Idempotency-Key"]);
  callbacks.onSuccess({ name: "Alice", state: "pending", action: "grant" });
  expect(announce).toHaveBeenCalledWith(
    "Requested grant of Configuration Manager for Alice. Pending administrator review."
  );
});
