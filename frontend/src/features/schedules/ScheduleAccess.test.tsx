// @vitest-environment jsdom
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

// Node's Request needs an origin for the browser client's relative API URLs.
vi.hoisted(() => {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  const NodeRequest = globalThis.Request;
  globalThis.Request = class extends NodeRequest {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(typeof input === "string" ? new URL(input, "http://sync.test") : input, init);
    }
  };
});

import { queryClient } from "#/api/client";
import { clearToken, getToken, setToken } from "#/api/token";
import type { Principal, Schedule } from "#/api/types";

import { SchedulePage } from "./SchedulePage";

// jsdom has no layout: the form brings a field with a problem into view.
Element.prototype.scrollIntoView = vi.fn();

type Permissions = NonNullable<Principal["permissions"]>;
const viewer: Permissions = ["read-plan-schedules", "read-write-schedules"];
const planner: Permissions = ["read-plan-schedules", "manage-plan-schedules"];
const applier: Permissions = ["read-write-schedules", "manage-write-schedules"];

const AT = "2026-12-01T10:00:00Z";

function schedule(over: Partial<Schedule> = {}): Schedule {
  return {
    schedule_id: "s-1",
    name: "nightly",
    config_id: "inventory",
    registry_version: 1,
    cron: "0 2 * * *",
    timezone: "UTC",
    operation: "sync",
    write_target: "branch-review",
    write_when_left_out: false,
    overlap_policy: "reject",
    start_late_by_at_most_seconds: 3600,
    state: "active",
    owner: "alice",
    prefect_synced: true,
    consecutive_failures: 0,
    created_at: AT,
    updated_at: AT,
    ...over,
  };
}

interface Sent {
  method: string;
  path: string;
  body: unknown;
}

/** Opens the page of `stored` as the account `actor` with `permissions`; returns the requests sent. */
function openPage(actor: string, permissions: Permissions, stored: Schedule) {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
      unobserve() {}
    }
  );
  const root = createRootRoute({ component: Outlet });
  const tree = root.addChildren([
    createRoute({
      getParentRoute: () => root,
      path: "/schedules/$scheduleId",
      component: () => <SchedulePage scheduleId="s-1" />,
    }),
  ]);
  const router = createRouter({
    routeTree: tree,
    history: createMemoryHistory({ initialEntries: ["/schedules/s-1"] }),
  });
  const endpoints: Record<string, unknown> = {
    "/me": { actor, administrator: false, permissions, approval_required: false },
    "/schedules/s-1": stored,
    "/configs": { items: [{ config_id: "inventory", name: "Inventory", latest_version: 1 }] },
    "/configs/inventory/versions": { items: [{ registry_version: 1 }], next_cursor: null },
    "/runs": { items: [], next_cursor: null },
    "/events": { items: [], total: 0 },
  };
  const sent: Sent[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (request.method === "POST") {
      const body = await request.json().catch(() => null);
      sent.push({ method: "POST", path, body });
      if (path === "/schedules/next-starts") return Response.json({ starts: [] });
      if (path === "/schedules/s-1/take-over")
        return Response.json({ ...stored, state: "active", state_reason: null, owner: actor });
      return Response.json({ ...stored, ...(body as object) });
    }
    if (!(path in endpoints))
      return Response.json(
        { error: { status: 404, code: "not-found", message: "not found" } },
        { status: 404 }
      );
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  return sent;
}

afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

const ACTIONS = ["Change", "Pause", "Resume", "Delete", "Take over", "Review and re-enable"];
const shownActions = () => ACTIONS.filter((name) => screen.queryByRole("button", { name }));

it.each([
  ["a Viewer", viewer, schedule()],
  ["a Planner on a write schedule", [...viewer, ...planner], schedule()],
  [
    "an Applier on a plan schedule",
    [...viewer, ...applier],
    schedule({ operation: "plan", write_target: null }),
  ],
] as const)("shows %s the schedule read-only", async (_, permissions, stored) => {
  openPage("dave", [...permissions], stored);
  await screen.findByRole("heading", { name: "nightly" });
  await screen.findByText("Owner:", { exact: false });
  expect(shownActions()).toEqual([]);
});

it("offers an Applier the actions on a write schedule", async () => {
  openPage("bob", [...viewer, ...applier], schedule());
  await screen.findByRole("heading", { name: "nightly" });
  await waitFor(() => expect(shownActions()).toEqual(["Change", "Pause", "Delete", "Take over"]));
});

it("explains a pause for a lost role and re-enables it under a different Applier", async () => {
  const sent = openPage(
    "bob",
    [...viewer, ...applier],
    schedule({ state: "paused", state_reason: "permission-lost" })
  );
  const explanation =
    "alice no longer holds the Applier role, which this write schedule needs. The schedule was paused before its next start, and that start did not run.";
  expect(await screen.findByText(explanation)).toBeDefined();
  fireEvent.click(await screen.findByRole("button", { name: "Review and re-enable" }));
  const dialog = await screen.findByRole("dialog");
  within(dialog).getByText("Review and re-enable this schedule");
  within(dialog).getByText(explanation);
  expect(dialog.textContent).toContain("Its next starts run under your account, bob.");
  expect(dialog.textContent).toContain("still holds Applier or is an administrator");
  fireEvent.click(within(dialog).getByRole("button", { name: "Re-enable schedule" }));
  await waitFor(() => expect(sent.map((r) => r.path)).toContain("/schedules/s-1/take-over"));
});

it("offers no re-enabling to a Planner for a write schedule paused for a lost role", async () => {
  openPage(
    "carol",
    [...viewer, ...planner],
    schedule({ state: "paused", state_reason: "permission-lost" })
  );
  await screen.findByText(/alice no longer holds the Applier role/);
  expect(shownActions()).toEqual([]);
});

it("requires an explicit write target to change a plan schedule into one that writes", async () => {
  const sent = openPage(
    "bob",
    [...viewer, ...planner, ...applier],
    schedule({ operation: "plan", write_target: null })
  );
  fireEvent.click(await screen.findByRole("button", { name: "Change" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).queryByRole("radio", { name: /Branch review/ })).toBeNull();
  fireEvent.click(within(dialog).getByRole("radio", { name: /Plan and write/ }));
  const review = within(dialog).getByRole("radio", { name: /Branch review/ }) as HTMLInputElement;
  expect(review.checked).toBe(false);
  fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
  await within(dialog).findAllByText("Choose where each run writes.");
  expect(sent.filter((r) => r.path === "/schedules/s-1/change")).toEqual([]);
  fireEvent.click(review);
  fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(sent.filter((r) => r.path === "/schedules/s-1/change")).toEqual([
      {
        method: "POST",
        path: "/schedules/s-1/change",
        body: { operation: "sync", write_target: "branch-review" },
      },
    ])
  );
});

it("does not let a Planner turn a plan schedule into one that writes", async () => {
  openPage("carol", [...viewer, ...planner], schedule({ operation: "plan", write_target: null }));
  fireEvent.click(await screen.findByRole("button", { name: "Change" }));
  const dialog = await screen.findByRole("dialog");
  const write = within(dialog).getByRole("radio", { name: /Plan and write/ }) as HTMLInputElement;
  expect(write.disabled).toBe(true);
  within(dialog).getByText("Plan and write needs Applier or an administrator.");
});
