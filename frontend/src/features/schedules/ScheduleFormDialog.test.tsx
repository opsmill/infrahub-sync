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
import { configVersionQuery } from "#/api/queries";
import { clearToken, getToken, setToken } from "#/api/token";

import { ScheduleFormDialog } from "./ScheduleFormDialog";

// jsdom has no layout: the form brings a field with a problem into view.
Element.prototype.scrollIntoView = vi.fn();

// Item 8 (product owner, 2026-12-09): for a destination without branches, a sync schedule writes
// directly to the destination. The Sync API accepts only `write_target: "default-branch"` for it
// (spec 036 T033, `test_a_schedule_of_a_destination_without_branches_needs_the_explicit_default_branch`),
// and creating the schedule is the approval (constitution Principle I).

const PEERING_MANAGER = {
  name: "peeringmanager",
  settings: { url: "https://demo.peering-manager.net" },
};
const INFRAHUB = { name: "infrahub", settings: { url: "http://infrahub-server:8000" } };

let created: Record<string, unknown>[] = [];

function open(destination: Record<string, unknown> | null, held?: Promise<void>) {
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
  created = [];
  const endpoints: Record<string, unknown> = {
    "/me": {
      actor: "alice",
      administrator: false,
      permissions: ["read-write-schedules", "manage-write-schedules", "manage-plan-schedules"],
    },
    "/configs/to-pm/versions": { items: [{ registry_version: 1 }], next_cursor: null },
  };
  if (destination)
    endpoints["/configs/to-pm/versions/1"] = {
      declared_content: { configuration: { source: { name: "infrahub" }, destination } },
    };
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (held && path === "/configs/to-pm/versions/1") await held;
    if (request.method === "POST") {
      const body = await request.json().catch(() => null);
      if (path === "/schedules/next-starts") return Response.json({ starts: [] });
      created.push(body);
      return Response.json({ schedule_id: "s-1", ...body }, { status: 201 });
    }
    if (!(path in endpoints))
      return Response.json(
        { error: { status: 404, code: "not-found", message: "not found" } },
        { status: 404 }
      );
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  const root = createRootRoute({ component: Outlet });
  const tree = root.addChildren([
    createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <ScheduleFormDialog
          target={{
            mode: "create",
            config: { configId: "to-pm", name: "to-pm", latestVersion: 1 },
          }}
          onClose={vi.fn()}
        />
      ),
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/schedules/$scheduleId",
      component: () => null,
    }),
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

async function createSchedule() {
  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "nightly" } });
  fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
  await waitFor(() => expect(created).toHaveLength(1));
  return created[0];
}

it("offers only the direct write to a destination without branches and creates it as the API requires", async () => {
  open(PEERING_MANAGER);

  expect(
    await screen.findByText("Each run plans, then writes the changes to Peering Manager.")
  ).toBeTruthy();
  const targets = screen.getByRole("group", { name: "Write target" });
  const options = within(targets).getAllByRole("radio");
  expect(options).toHaveLength(1);
  expect(within(targets).getByText("Write directly to Peering Manager")).toBeTruthy();
  expect(within(targets).queryByText(/branch/i)).toBeNull();
  expect((options[0] as HTMLInputElement).checked).toBe(true);

  const body = await createSchedule();

  expect(body).toMatchObject({
    config_id: "to-pm",
    registry_version: 1,
    operation: "sync",
    write_target: "default-branch",
  });
});

it("keeps branch review and the default branch for Infrahub", async () => {
  open(INFRAHUB);

  expect(
    await screen.findByText("Each run plans, then writes the changes to Infrahub.")
  ).toBeTruthy();
  const targets = screen.getByRole("group", { name: "Write target" });
  expect(within(targets).getAllByRole("radio")).toHaveLength(2);
  expect(within(targets).getByText("Branch review")).toBeTruthy();
  expect(within(targets).getByText("Default branch")).toBeTruthy();

  const body = await createSchedule();

  expect(body).toMatchObject({ operation: "sync", write_target: "branch-review" });
});

it("does not create the schedule until the destination of the version is read", async () => {
  let release = () => {};
  open(PEERING_MANAGER, new Promise<void>((resolve) => (release = resolve)));

  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "nightly" } });
  fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));

  expect(await screen.findAllByText("Loading the destination of this version.")).not.toHaveLength(
    0
  );
  expect(created).toHaveLength(0);

  release();
  expect(
    await screen.findByText("Each run plans, then writes the changes to Peering Manager.")
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Create schedule" }));
  await waitFor(() => expect(created).toHaveLength(1));

  expect(created[0]).toMatchObject({ operation: "sync", write_target: "default-branch" });
});

it("leaves the write target to the Sync API when the version cannot be read", async () => {
  open(null);
  const { queryKey } = configVersionQuery("to-pm", 1);
  await waitFor(() => expect(queryClient.getQueryState(queryKey)?.status).toBe("error"));

  const body = await createSchedule();

  expect(body).toMatchObject({ operation: "sync", write_target: "branch-review" });
});
