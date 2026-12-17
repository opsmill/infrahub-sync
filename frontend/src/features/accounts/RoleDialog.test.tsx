// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "#/api/types.generated";
import { RoleDialog } from "./RoleDialog";

const { mutateAsync, announce } = vi.hoisted(() => ({ mutateAsync: vi.fn(), announce: vi.fn() }));
vi.mock("#/components/announcer", () => ({ announce }));
vi.mock("#/api/actions", () => ({
  useChangeRole: () => ({ mutateAsync, reset: vi.fn(), isPending: false }),
}));
afterEach(() => {
  cleanup();
  mutateAsync.mockReset();
  announce.mockClear();
});

const principal = {
  actor: "Jo",
  administrator: true,
  roles: [],
  permissions: [],
  handoff_required_for: [],
};

type Role = components["schemas"]["Role"];
const account = (roles: Role[]) => ({
  name: "Alice",
  roles,
  handoff_required_for: [],
  administrator: false,
  disabled: false,
  environment_managed: false,
  created_at: "2026-12-01T10:00:00Z",
});

async function addRole(name: string) {
  const trigger = screen.getByRole("button", { name: "Add a role" });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  fireEvent.keyUp(trigger, { key: "ArrowDown" });
  const item = await screen.findByRole("menuitem", { name: new RegExp(name) });
  fireEvent.click(item);
}

it("saves nothing until a role changes", () => {
  render(<RoleDialog requester={principal} onClose={vi.fn()} account={account([])} />);
  expect(screen.getByRole("button", { name: "Save roles" }).getAttribute("aria-disabled")).toBe(
    "true"
  );
});

it("submits one grant for each role that is added, with its own key", async () => {
  mutateAsync.mockResolvedValue({ name: "Alice", state: "applied", action: "grant" });
  const onClose = vi.fn();
  render(<RoleDialog requester={principal} onClose={onClose} account={account([])} />);
  await addRole("Adapter Manager");
  await addRole("Credential Manager");
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(mutateAsync.mock.calls.map(([request]) => request.body)).toEqual([
    { role: "adapter-manager", action: "grant" },
    { role: "credential-manager", action: "grant" },
  ]);
  const keys = mutateAsync.mock.calls.map(([request]) => request.params.header["Idempotency-Key"]);
  expect(new Set(keys).size).toBe(2);
});

it("submits a revoke for a role that is removed, and keeps the role until saved", async () => {
  mutateAsync.mockResolvedValue({ name: "Alice", state: "applied", action: "revoke" });
  render(
    <RoleDialog requester={principal} onClose={vi.fn()} account={account(["adapter-manager"])} />
  );
  fireEvent.click(screen.getByRole("button", { name: "Remove Adapter Manager" }));
  expect(screen.getByRole("button", { name: "Undo the removal of Adapter Manager" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
  expect(mutateAsync.mock.calls[0][0].body).toEqual({ role: "adapter-manager", action: "revoke" });
});

it("undoing a removal leaves nothing to save", () => {
  render(
    <RoleDialog requester={principal} onClose={vi.fn()} account={account(["adapter-manager"])} />
  );
  fireEvent.click(screen.getByRole("button", { name: "Remove Adapter Manager" }));
  fireEvent.click(screen.getByRole("button", { name: "Undo the removal of Adapter Manager" }));
  expect(screen.getByRole("button", { name: "Save roles" }).getAttribute("aria-disabled")).toBe(
    "true"
  );
});

it("reuses the key of a change on a second submit and reports a pending grant", async () => {
  mutateAsync.mockRejectedValueOnce(new Error("offline"));
  mutateAsync.mockResolvedValueOnce({ name: "Alice", state: "pending", action: "grant" });
  render(
    <RoleDialog
      requester={{ ...principal, administrator: false }}
      account={account([])}
      onClose={vi.fn()}
    />
  );
  await addRole("Configuration Manager");
  const button = screen.getByRole("button", { name: "Request role changes" });
  fireEvent.click(button);
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
  fireEvent.click(button);
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2));
  const [[first], [second]] = mutateAsync.mock.calls;
  expect(second.params.header["Idempotency-Key"]).toBe(first.params.header["Idempotency-Key"]);
  await waitFor(() =>
    expect(announce).toHaveBeenCalledWith(
      "Requested grant of Configuration Manager for Alice. Pending administrator review."
    )
  );
});
