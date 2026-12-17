// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "#/api/types.generated";
import { RoleDialog } from "./RoleDialog";

const { mutateAsync, announce, token } = vi.hoisted(() => ({
  mutateAsync: vi.fn(),
  announce: vi.fn(),
  token: { value: "session-one" as string | undefined },
}));
vi.mock("#/components/announcer", () => ({ announce }));
vi.mock("#/api/token", async (original) => ({
  ...(await original<typeof import("#/api/token")>()),
  getToken: () => token.value,
}));
vi.mock("#/api/actions", () => ({
  useChangeRole: () => ({ mutateAsync, reset: vi.fn(), isPending: false }),
}));
afterEach(() => {
  cleanup();
  mutateAsync.mockReset();
  announce.mockClear();
  token.value = "session-one";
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

function addRole(name: string) {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(name) }));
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
  addRole("Adapter Manager");
  addRole("Credential Manager");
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
  addRole("Adapter Manager");
  expect(screen.getByRole("button", { name: /Adapter Manager/ }).getAttribute("aria-pressed")).toBe(
    "false"
  );
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
  expect(mutateAsync.mock.calls[0][0].body).toEqual({ role: "adapter-manager", action: "revoke" });
});

it("turning a role off and on again leaves nothing to save", () => {
  render(
    <RoleDialog requester={principal} onClose={vi.fn()} account={account(["adapter-manager"])} />
  );
  addRole("Adapter Manager");
  addRole("Adapter Manager");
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
  addRole("Configuration Manager");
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

it("after a failure, keeps as done the changes that took effect and sends only the others again", async () => {
  mutateAsync.mockResolvedValueOnce({ name: "Alice", state: "applied", action: "grant" });
  mutateAsync.mockRejectedValueOnce(new Error("offline"));
  mutateAsync.mockResolvedValueOnce({ name: "Alice", state: "applied", action: "grant" });
  render(<RoleDialog requester={principal} onClose={vi.fn()} account={account([])} />);
  addRole("Adapter Manager");
  addRole("Credential Manager");
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: /Adapter Manager/ }).textContent).not.toContain("new")
  );
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(3));
  expect(mutateAsync.mock.calls[2][0].body).toEqual({
    role: "credential-manager",
    action: "grant",
  });
  expect(mutateAsync.mock.calls[2][0].params.header["Idempotency-Key"]).toBe(
    mutateAsync.mock.calls[1][0].params.header["Idempotency-Key"]
  );
});

it("blocks a grant that waits for a credential handoff, and says why", () => {
  render(
    <RoleDialog
      requester={principal}
      onClose={vi.fn()}
      account={{ ...account([]), handoff_required_for: ["credential-manager"] }}
    />
  );
  const row = screen.getByRole("button", { name: /Credential Manager/ });
  expect(row.hasAttribute("disabled")).toBe(true);
  expect(row.textContent).toContain("Complete the credential handoff first");
  expect(screen.getByRole("button", { name: /Adapter Manager/ }).hasAttribute("disabled")).toBe(
    false
  );
});

it("sends removals before grants, so a stopped swap never adds access", async () => {
  mutateAsync.mockResolvedValue({ name: "Alice", state: "applied", action: "grant" });
  render(
    <RoleDialog requester={principal} onClose={vi.fn()} account={account(["credential-manager"])} />
  );
  addRole("Adapter Manager");
  addRole("Credential Manager");
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2));
  expect(mutateAsync.mock.calls.map(([request]) => request.body.action)).toEqual([
    "revoke",
    "grant",
  ]);
});

it("stops the batch when another account signs in", async () => {
  mutateAsync.mockImplementation(async ({ body }) => {
    token.value = "session-two";
    return { name: "Alice", state: "applied", action: body.action };
  });
  const onClose = vi.fn();
  render(<RoleDialog requester={principal} onClose={onClose} account={account([])} />);
  addRole("Adapter Manager");
  addRole("Credential Manager");
  fireEvent.click(screen.getByRole("button", { name: "Save roles" }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(mutateAsync).toHaveBeenCalledTimes(1);
  expect(announce.mock.calls.at(-1)?.[0]).toMatch(/signed-in account changed/);
});

it("locks a role whose request was sent when a later change fails", async () => {
  mutateAsync.mockResolvedValueOnce({ name: "Alice", state: "pending", action: "grant" });
  mutateAsync.mockRejectedValueOnce(new Error("offline"));
  render(
    <RoleDialog
      requester={{ ...principal, administrator: false }}
      onClose={vi.fn()}
      account={account([])}
    />
  );
  addRole("Configuration Manager");
  addRole("Adapter Manager");
  fireEvent.click(screen.getByRole("button", { name: "Request role changes" }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2));
  const sentRow = await screen.findByRole("button", { name: /Configuration Manager/ });
  await waitFor(() => expect(sentRow.hasAttribute("disabled")).toBe(true));
  expect(sentRow.textContent).toContain("request sent");
});
