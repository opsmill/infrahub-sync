// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Principal } from "#/api/types";
import { RoleRequests } from "./RoleRequests";

const { mutate, page } = vi.hoisted(() => ({ mutate: vi.fn(), page: vi.fn() }));
vi.mock("#/api/actions", () => ({ useDecideRoleRequest: () => ({ mutate, isPending: false }) }));
vi.mock("@tanstack/react-query", async (original) => ({
  ...(await original<typeof import("@tanstack/react-query")>()),
  useQuery: page,
}));

const request = {
  request_id: "req-1",
  requester: "Jo",
  name: "Alice",
  role: "adapter-manager",
  action: "grant",
  state: "pending",
};
const base: Principal = {
  actor: "Jo",
  administrator: false,
  permissions: ["manage-accounts", "request-roles"],
  roles: ["account-manager"],
  handoff_required_for: [],
  approval_required: false,
  source_builds: false,
  prebuilt_installs: false,
};
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it.each([
  { who: "requester", actor: "Jo", review: true },
  { who: "target", actor: "Alice", review: true },
  { who: "manager", actor: "Jo", review: false },
])("withholds decision buttons from the $who", ({ actor, review }) => {
  page.mockReturnValue({ data: [request] });
  render(
    <RoleRequests
      principal={{
        ...base,
        actor,
        administrator: review,
        permissions: review ? ["decide-role-requests"] : base.permissions,
      }}
    />
  );
  expect(screen.getByText("Jo requested a grant of Adapter Manager for Alice.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Decline" })).toBeNull();
});

it("reuses one decision key on retry and shows the decider after approval", () => {
  const admin: Principal = {
    ...base,
    actor: "Sam",
    administrator: true,
    permissions: ["decide-role-requests"],
  };
  page.mockReturnValue({ data: [request] });
  const view = render(<RoleRequests principal={admin} />);
  const button = screen.getByRole("button", { name: "Approve" });
  fireEvent.click(button);
  fireEvent.click(button);
  const [first, second] = mutate.mock.calls;
  expect(first[0].body).toEqual({ decision: "approve" });
  expect(first[0].params.header["Idempotency-Key"]).toBeTruthy();
  expect(second[0]).toEqual(first[0]);
  page.mockReturnValue({ data: [{ ...request, state: "approved", decider: "Sam" }] });
  view.rerender(<RoleRequests principal={admin} />);
  expect(screen.getByText("Approved by Sam")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});
