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
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

import { StartRunDialog } from "./StartRunDialog";

// Product owner, 2026-12-09: a destination without branches (any adapter but `infrahub`) has no
// branch to write to, so the form that starts a run shows no branch field and sends no branch.

const PEERING_MANAGER = {
  name: "peeringmanager",
  settings: { url: "https://demo.peering-manager.net" },
};
const INFRAHUB = { name: "infrahub", settings: { url: "http://infrahub-server:8000" } };

let posted: Record<string, unknown>[] = [];

function open(destination: Record<string, unknown>, prefill?: string) {
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  posted = [];
  const config = { config_id: "to-pm", name: "to-pm", latest_version: 1 };
  const endpoints: Record<string, unknown> = {
    "/me": { actor: "alice", administrator: false, permissions: ["plan", "sync"] },
    "/configs/to-pm": config,
    "/configs/to-pm/versions/1": {
      declared_content: { configuration: { source: { name: "infrahub" }, destination } },
    },
    "/health": { workers: { state: "unknown", items: [] }, dependencies: [] },
    "/runs": { items: [] },
  };
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (request.method === "POST") {
      posted.push(await request.json());
      return Response.json({ run: { run_id: "run-2" } }, { status: 202 });
    }
    if (!(path in endpoints)) throw new Error(`Unexpected GET ${path}`);
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  const root = createRootRoute({ component: Outlet });
  const tree = root.addChildren([
    createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <StartRunDialog
          target={{ configId: "to-pm", name: "to-pm", version: 1, branch: prefill }}
          onClose={vi.fn()}
        />
      ),
    }),
    createRoute({ getParentRoute: () => root, path: "/runs/$runId", component: () => null }),
  ]);
  const router = createRouter({
    routeTree: tree,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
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

it("shows no branch field for a destination without branches and sends no branch", async () => {
  open(PEERING_MANAGER, "feature-x");

  await screen.findByText(/Writes to Peering Manager/);
  await waitFor(() => expect(screen.queryByLabelText("Destination branch")).toBeNull());
  expect(screen.queryByText(/Leave empty to write to main/)).toBeNull();
  expect(screen.queryByText(/branch/i)).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Create plan" }));

  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].branch).toBeNull();
});

it("names the destination, not a branch, in the confirmation of a sync without branches", async () => {
  open(PEERING_MANAGER);

  await screen.findByText(/Writes to Peering Manager/);
  fireEvent.click(screen.getByRole("radio", { name: /Sync without review/ }));

  expect(
    await screen.findByText("I confirm this run writes to Peering Manager without a review.")
  ).toBeTruthy();
});

it("keeps the branch field for Infrahub and sends the typed branch", async () => {
  open(INFRAHUB);

  const field = await screen.findByLabelText("Destination branch");
  await screen.findByText(/Leave empty to write to main/);
  fireEvent.change(field, { target: { value: "feature-x" } });
  fireEvent.click(screen.getByRole("button", { name: "Create plan" }));

  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].branch).toBe("feature-x");
});
