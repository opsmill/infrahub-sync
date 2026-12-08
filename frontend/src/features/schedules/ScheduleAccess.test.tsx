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

// Every account holds every schedule permission; an older Sync API can answer part of them.
type Permissions = NonNullable<Principal["permissions"]>;
const reads: Permissions = ["read-plan-schedules", "read-write-schedules"];
const managesPlan: Permissions = ["read-plan-schedules", "manage-plan-schedules"];
const managesWrite: Permissions = ["read-write-schedules", "manage-write-schedules"];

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
function openPage(
  actor: string,
  permissions: Permissions,
  stored: Schedule,
  approvalRequired = false
) {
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
    "/me": { actor, administrator: false, permissions, approval_required: approvalRequired },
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

const ACTIONS = ["Change", "Pause", "Resume", "Delete", "Take over"];
const shownActions = () => ACTIONS.filter((name) => screen.queryByRole("button", { name }));

it.each([
  ["an account that reads schedules only", reads, schedule()],
  [
    "an account that manages plan schedules only, on a write schedule",
    [...reads, ...managesPlan],
    schedule(),
  ],
  [
    "an account that manages write schedules only, on a plan schedule",
    [...reads, ...managesWrite],
    schedule({ operation: "plan", write_target: null }),
  ],
] as const)("shows %s the schedule read-only", async (_, permissions, stored) => {
  openPage("dave", [...permissions], stored);
  await screen.findByRole("heading", { name: "nightly" });
  await screen.findByText("Owner:", { exact: false });
  expect(shownActions()).toEqual([]);
});

it("offers an account that manages write schedules the actions on a write schedule", async () => {
  openPage("bob", [...reads, ...managesWrite], schedule());
  await screen.findByRole("heading", { name: "nightly" });
  await waitFor(() => expect(shownActions()).toEqual(["Change", "Pause", "Delete", "Take over"]));
});

it("requires an explicit write target to change a plan schedule into one that writes", async () => {
  const sent = openPage(
    "bob",
    [...reads, ...managesPlan, ...managesWrite],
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

it("does not let an account that manages plan schedules only make a plan schedule write", async () => {
  openPage(
    "carol",
    [...reads, ...managesPlan],
    schedule({ operation: "plan", write_target: null })
  );
  fireEvent.click(await screen.findByRole("button", { name: "Change" }));
  const dialog = await screen.findByRole("dialog");
  const write = within(dialog).getByRole("radio", { name: /Plan and write/ }) as HTMLInputElement;
  expect(write.disabled).toBe(true);
  within(dialog).getByText(
    "Your account does not have permission to manage schedules that plan and write."
  );
});

it.each([
  [
    "writes to the default branch while the Sync API requires approval",
    "default-branch",
    true,
    true,
  ],
  ["writes to a review branch while the Sync API requires approval", "branch-review", true, false],
  [
    "writes to the default branch while the Sync API requires no approval",
    "default-branch",
    false,
    false,
  ],
] as const)("says whether a schedule whose owner is not found stays stopped after a take-over when it %s", async (_, writeTarget, approvalRequired, staysStopped) => {
  openPage(
    "bob",
    [...reads, ...managesWrite],
    schedule({ state: "stopped", state_reason: "owner-not-found", write_target: writeTarget }),
    approvalRequired
  );
  fireEvent.click(await screen.findByRole("button", { name: "Take over" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("bob");
  const note = within(dialog).queryByText(
    /The schedule stays stopped: it writes to the default branch/
  );
  expect(note !== null).toBe(staysStopped);
});
