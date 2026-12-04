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
import { act, cleanup, render, screen } from "@testing-library/react";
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

import { fetchClient, queryClient } from "#/api/client";
import { clearToken, getToken, setToken } from "#/api/token";
import type { Principal } from "#/api/types";

import { ConfigurationAccess } from "./ConfigurationAccess";
import { ConfigurationPage } from "./ConfigurationPage";
import { ConfigurationsPage } from "./ConfigurationsPage";

function openPage(url: string, permissions: Principal["permissions"]) {
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("scrollTo", vi.fn());
  const root = createRootRoute({ component: Outlet });
  const tree = root.addChildren([
    createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <ConfigurationAccess>
          <ConfigurationsPage
            query=""
            state="all"
            onQueryChange={vi.fn()}
            onStateChange={vi.fn()}
          />
        </ConfigurationAccess>
      ),
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/configs/$configId",
      component: () => (
        <ConfigurationAccess>
          <ConfigurationPage configId="inventory" />
        </ConfigurationAccess>
      ),
    }),
  ]);
  const router = createRouter({
    routeTree: tree,
    history: createMemoryHistory({ initialEntries: [url] }),
  });
  const config = { config_id: "inventory", name: "Network inventory", latest_version: 1 };
  const endpoints: Record<string, unknown> = {
    "/me": { actor: "alice", administrator: false, permissions },
    "/configs": { items: [config] },
    "/configs/inventory": config,
    "/configs/inventory/versions": {
      items: [{ registry_version: 1, registered_by: "alice", created_at: "2026-12-01T10:00:00Z" }],
    },
    "/configs/inventory/versions/1": {
      declared_content: {
        configuration: { source: { name: "netbox" }, destination: { name: "infrahub" } },
      },
    },
  };
  const reads: string[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (request.method === "POST")
      return Response.json(
        { error: { code: "forbidden", status: 403, message: "Configuration Manager required" } },
        { status: 403 }
      );
    reads.push(path);
    if (!(path in endpoints)) throw new Error(`Unexpected GET ${path}`);
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  return reads;
}

afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("shows a publisher the configuration catalog without requiring run history", async () => {
  const reads = openPage("/", ["read-configurations", "manage-configurations"]);
  expect(
    (await screen.findByRole("link", { name: "Network inventory" })).getAttribute("href")
  ).toBe("/configs/inventory");
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "choose a file" }).disabled).toBe(
    false
  );
  expect(reads).not.toContain("/runs");
});

it("shows the registrant on a direct version URL and refreshes access after a refusal", async () => {
  const permissions: Principal["permissions"] = ["read-configurations", "manage-configurations"];
  const reads = openPage("/configs/inventory?version=1", permissions);
  await screen.findByText(/Registered by alice/);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "choose a file" }).disabled).toBe(
    false
  );
  expect(screen.queryByRole("button", { name: "Start run" })).toBeNull();
  expect(reads.some((path) => path.startsWith("/runs") || path.startsWith("/schedules"))).toBe(
    false
  );
  permissions.splice(0);
  await act(async () => {
    const result = await fetchClient.POST("/configs/validate", { body: { document: "{}" } });
    expect(result.response.status).toBe(403);
  });
  await screen.findByRole("heading", { name: "Configuration access required" });
  expect(screen.queryByText(/Registered by alice/)).toBeNull();
  expect(screen.queryByRole("button", { name: "choose a file" })).toBeNull();
});

it("refuses a direct URL for an account with no roles before fetching configuration content", async () => {
  const reads = openPage("/configs/inventory", []);
  await screen.findByRole("heading", { name: "Configuration access required" });
  expect(reads).toEqual(["/me"]);
});
