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
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

// Node's Request needs an origin for the browser client's relative API URLs.
vi.hoisted(() => {
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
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

import { fetchClient, queryClient } from "#/api/client";
import { clearToken, getToken, setToken } from "#/api/token";
import type { Principal } from "#/api/types";

import { RunAccess } from "./RunAccess";
import { RunPage } from "./RunPage";
import { RunsPage } from "./RunsPage";
import { StartRunDialog } from "./StartRunDialog";

// Every account holds every run permission. The web interface still checks each one, because an
// older Sync API can answer part of them; these sets are such answers.
type Permissions = NonNullable<Principal["permissions"]>;
const reads: Permissions = ["read-runs", "read-plans"];
const plans: Permissions = [
  ...reads,
  "read-configurations",
  "plan",
  "cancel-plan",
  "read-plan-schedules",
];
const approves: Permissions = [...reads, "verify", "approve", "cancel-verify"];
const writes: Permissions = [
  ...reads,
  "read-configurations",
  "sync",
  "verify",
  "cancel-verify",
  "apply",
  "resume",
  "cancel-write",
  "read-results",
  "read-write-schedules",
];
const readsAll: Permissions = [
  ...reads,
  "read-configurations",
  "read-artifacts",
  "read-logs",
  "read-plan-schedules",
  "read-write-schedules",
  "read-results",
];
type Options = {
  url?: string;
  stage?: string;
  owner?: string;
  scheduled?: boolean;
  resumable?: boolean;
  planOnly?: boolean;
  approvalRequired?: boolean;
  /** The schedule filter of the runs page. */
  schedule?: string;
};

/** The answers of the open page's Sync API; a test changes them to change what the API answers. */
let endpoints: Record<string, unknown> = {};

function openPage(permissions: Permissions, options: Options = {}) {
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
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
      path: "/runs/$runId",
      component: () => (
        <RunAccess>
          <RunPage runId="run-1" />
        </RunAccess>
      ),
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/runs",
      component: () => (
        <RunAccess>
          <RunsPage schedule={options.schedule} />
        </RunAccess>
      ),
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/start",
      component: () => (
        <StartRunDialog
          target={{
            configId: "inventory",
            name: "Inventory",
            version: 1,
            planOnly: options.planOnly,
          }}
          onClose={vi.fn()}
        />
      ),
    }),
  ]);
  const router = createRouter({
    routeTree: tree,
    history: createMemoryHistory({ initialEntries: [options.url ?? "/runs/run-1"] }),
  });
  const at = "2026-12-01T10:00:00Z";
  const run = {
    run_id: "run-1",
    config_id: "inventory",
    registry_version: 1,
    configuration_reference: "Inventory",
    actor: options.owner ?? "another operator",
    trigger_type: options.scheduled ? "scheduled" : "manual",
    schedule_id: options.scheduled ? "s-example" : null,
    started_at: at,
    finished_at: at,
    operation: "plan",
    phase: options.resumable ? "abandoned" : options.stage === "plan" ? "accepted" : "planned",
    outcome: options.resumable ? "abandoned" : "planned",
    audit_links: [],
    results: {},
    artifact_refs: [
      {
        artifact_id: "plan-review",
        kind: "saved-plan-review",
        digest: "a".repeat(64),
        size: 15,
        created_at: at,
        media_type: "application/json",
      },
    ],
    summary: { by_action: { create: 1 }, sync_name: "Inventory" },
  };
  const orchestration = options.stage
    ? [{ purpose: options.stage, submitted_at: at, terminal_at: null, flow_run_id: "stage-1" }]
    : [];
  const config = { config_id: "inventory", name: "Inventory", latest_version: 1 };
  endpoints = {
    "/me": {
      actor: "alice",
      administrator: false,
      permissions,
      approval_required: options.approvalRequired ?? false,
    },
    "/runs/run-1": {
      run,
      orchestration,
      apply_progress: options.resumable ? { resumable: true, verify_required: false } : null,
    },
    "/runs": { items: [run] },
    "/runs/run-1/plan": {
      checksum: "a".repeat(64),
      checksum_ok: true,
      operations: [],
      summary: { by_action: { create: 1 }, deletes_not_executed: 0, left_out: 0 },
    },
    "/configs": { items: [config] },
    "/configs/inventory": config,
    "/configs/inventory/versions/1": {
      declared_content: {
        configuration: { source: { name: "netbox" }, destination: { name: "infrahub" } },
      },
    },
    "/health": { workers: { state: "unknown", items: [] }, dependencies: [] },
    "/schedules/s-example": { schedule_id: "s-example", name: "Nightly plan", operation: "plan" },
  };
  const paths: string[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    paths.push(path);
    if (request.method === "POST")
      return Response.json(
        {
          error: {
            status: 403,
            code: "forbidden",
            message: "this operation requires an administrator",
          },
        },
        { status: 403 }
      );
    if (!(path in endpoints)) throw new Error(`Unexpected GET ${path}`);
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  return paths;
}
afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it.each([
  [
    "every run permission",
    [...readsAll, ...plans, ...approves, ...writes],
    ["Approve the plan", "Apply 1 change", "Check the plan", "Withdraw plan"],
  ],
  ["plan permissions only", plans, ["Withdraw plan"]],
  ["approve permissions only", approves, ["Approve the plan", "Check the plan"]],
  ["write permissions only", writes, ["Apply 1 change", "Check the plan"]],
  ["read permissions only", readsAll, []],
] as const)("shows an account with %s the permitted actions on another account's plan", async (_, permissions, expected) => {
  const paths = openPage([...permissions]);
  await screen.findByRole("heading", { name: "Inventory" });
  const actions = ["Withdraw plan", "Approve the plan", "Apply 1 change", "Check the plan"].filter(
    (name) => screen.queryByRole("button", { name })
  );
  expect(actions.sort()).toEqual([...expected].sort());
  expect(Boolean(screen.queryByRole("heading", { name: /Files kept for this run/ }))).toBe(
    permissions.includes("read-artifacts")
  );
  if (!permissions.includes("read-configurations"))
    expect(paths.some((path) => path.startsWith("/configs"))).toBe(false);
});

const sets = { plans, writes, approves };
it.each([
  ["plan", "plans", true],
  ["plan", "writes", false],
  ["verify", "approves", true],
  ["verify", "writes", true],
  ["verify", "plans", false],
  ["apply", "writes", true],
  ["apply", "plans", false],
  ["resume", "writes", true],
  ["sync", "writes", true],
] as const)("checks cancellation of the %s stage with the %s permissions (allowed %s)", async (stage, set, allowed) => {
  openPage(sets[set], { stage });
  await screen.findByRole("heading", { name: "Inventory" });
  expect(Boolean(screen.queryByRole("button", { name: "Cancel run" }))).toBe(allowed);
  expect(screen.queryByRole("button", { name: "Withdraw plan" })).toBeNull();
});

it("keeps the stage an open cancel dialog was opened for after the stage ends", async () => {
  const paths = openPage(plans, { stage: "plan" });
  fireEvent.click(await screen.findByRole("button", { name: "Cancel run" }));
  const dialog = await screen.findByRole("dialog");
  within(dialog).getByRole("heading", { name: "Cancel the plan in progress" });
  const ended = endpoints["/runs/run-1"] as { run: Record<string, unknown> };
  endpoints["/runs/run-1"] = {
    ...ended,
    run: { ...ended.run, phase: "planned" },
    orchestration: [],
  };
  await act(() => queryClient.invalidateQueries());
  await within(dialog).findByText("The plan ended while this dialog was open.");
  within(dialog).getByRole("heading", { name: "Cancel the plan in progress" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel plan" }));
  expect(paths.filter((path) => path === "/runs/run-1/cancel")).toHaveLength(0);
});

it("allows self-approval until the next request reports revocation", async () => {
  const permissions = [...plans, ...approves];
  openPage(permissions, { owner: "alice" });
  await screen.findByRole("button", { name: "Approve the plan" });
  permissions.splice(0, permissions.length, ...plans);
  await act(async () => {
    const result = await fetchClient.POST("/runs/{run_id}/approve", {
      params: { path: { run_id: "run-1" }, header: { "Idempotency-Key": "old-key" } },
      body: { expected_checksum: "a".repeat(64) },
    });
    expect(result.response.status).toBe(403);
  });
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Approve the plan" })).toBeNull()
  );
  expect(screen.getByRole("button", { name: "Withdraw plan" })).toBeDefined();
});

it("refuses a run deep link before loading protected data", async () => {
  const paths = openPage([], { url: "/runs/run-1?changes=true" });
  await screen.findByRole("heading", { name: "Run access required" });
  expect(paths).toEqual(["/me"]);
});

it("lists runs for an account without configuration or schedule reads", async () => {
  const paths = openPage(approves, { url: "/runs" });
  await screen.findAllByRole("link", { name: /Inventory|inventory/ });
  expect(paths.some((path) => path.startsWith("/configs") || path.startsWith("/schedules"))).toBe(
    false
  );
});

it("shows the schedule filter to an account that reads only plan schedules", async () => {
  openPage(plans, { url: "/runs", schedule: "s-example" });
  expect(await screen.findByRole("link", { name: "Nightly plan" })).toBeDefined();
  expect(screen.getByRole("button", { name: "Remove schedule filter" })).toBeDefined();
});

it("shows a scheduled run to an account that cannot read schedules", async () => {
  const paths = openPage(approves, { scheduled: true });
  await screen.findByText("Started by a schedule");
  expect(paths.some((path) => path.startsWith("/schedules"))).toBe(false);
});

it.each([
  ["plan permissions only", plans, {}, true, false],
  ["write permissions only", writes, {}, false, true],
  ["plan and write permissions", [...plans, ...writes], {}, true, true],
  ["plan shortcut", [...plans, ...writes], { planOnly: true }, true, false],
  ["approval policy", [...plans, ...writes], { approvalRequired: true }, true, false],
] as const)("offers the allowed start modes for %s", async (_, permissions, options, plan, sync) => {
  openPage([...permissions], { url: "/start", ...options });
  await screen.findAllByRole("radio");
  expect(Boolean(screen.queryByRole("radio", { name: /Plan for review/ }))).toBe(plan);
  expect(Boolean(screen.queryByRole("radio", { name: /Sync without review/ }))).toBe(sync);
});

it("falls back to a plan when Sync without review stops being allowed in an open dialog", async () => {
  openPage([...plans, ...writes], { url: "/start" });
  fireEvent.click(await screen.findByRole("radio", { name: /Sync without review/ }));
  endpoints["/me"] = { ...(endpoints["/me"] as object), approval_required: true };
  await act(() => queryClient.invalidateQueries());
  await waitFor(() =>
    expect(screen.queryByRole("radio", { name: /Sync without review/ })).toBeNull()
  );
  expect((screen.getByRole("radio", { name: /Plan for review/ }) as HTMLInputElement).checked).toBe(
    true
  );
});

it.each([
  ["write permissions", writes, true],
  ["approve permissions only", approves, false],
] as const)("checks resume access with %s", async (_, permissions, allowed) => {
  openPage(permissions, { resumable: true });
  await screen.findByRole("heading", { name: "Inventory" });
  expect(Boolean(screen.queryByRole("button", { name: /^Resume/ }))).toBe(allowed);
});

it("refuses an apply in an open dialog after the apply permission is withdrawn", async () => {
  const permissions = [...readsAll, ...writes];
  const paths = openPage(permissions);
  fireEvent.click(await screen.findByRole("button", { name: "Apply 1 change" }));
  const confirm = await screen.findByRole("textbox", { name: /to confirm/ });
  fireEvent.change(confirm, { target: { value: "main" } });
  permissions.splice(0, permissions.length, ...readsAll);
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Apply 1 change" }));
  await screen.findByText(/does not have permission to apply this plan/);
  expect(paths.filter((path) => path === "/runs/run-1/apply")).toHaveLength(1);
  expect(screen.queryByRole("button", { name: "Apply 1 change" })).toBeNull();
});
