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
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

// Node's Request needs an origin for the browser client's relative API URLs.
vi.hoisted(() => {
  const NodeRequest = globalThis.Request;
  globalThis.Request = class extends NodeRequest {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(typeof input === "string" ? new URL(input, "http://sync.test") : input, init);
    }
  };
});

import { queryClient } from "#/api/client";
import { clearToken, getToken, setToken } from "#/api/token";
import type { Principal } from "#/api/types";

import { ConfigScheduleLine } from "./ScheduleLine";

type Permissions = NonNullable<Principal["permissions"]>;

/** Shows the schedule line of configuration `inventory` to an account with `permissions`. */
function showLine(permissions: Permissions, page: Record<string, unknown>) {
  const root = createRootRoute({ component: Outlet });
  const tree = root.addChildren([
    createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <ConfigScheduleLine configId="inventory" name="Inventory" latestVersion={1} />
      ),
    }),
  ]);
  const router = createRouter({
    routeTree: tree,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  const endpoints: Record<string, unknown> = {
    "/me": { actor: "pat", administrator: false, permissions, approval_required: false },
    "/schedules": page,
  };
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    return Response.json(endpoints[path] ?? {}, { status: path in endpoints ? 200 : 404 });
  });
  setToken("browser-test-session");
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
}

afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("says a write schedule exists that a Planner cannot view, with no create action", async () => {
  showLine(["read-plan-schedules", "manage-plan-schedules"], {
    items: [],
    next_cursor: null,
    hidden_operation: "sync",
  });

  expect(
    await screen.findByText(/This configuration has a write schedule that your account cannot view/)
  ).toBeTruthy();
  expect(screen.getByText(/Viewer, Applier or an administrator/)).toBeTruthy();
  expect(screen.queryByText("No schedule")).toBeNull();
  expect(screen.queryByRole("button", { name: /Create schedule/ })).toBeNull();
});

it("offers to create a schedule when the configuration has none", async () => {
  showLine(["read-plan-schedules", "manage-plan-schedules"], {
    items: [],
    next_cursor: null,
    hidden_operation: null,
  });

  expect(await screen.findByText("No schedule")).toBeTruthy();
  expect(await screen.findByRole("button", { name: /Create schedule/ })).toBeTruthy();
});
