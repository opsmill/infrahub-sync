// @vitest-environment jsdom
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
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
import { configVersionQuery } from "#/api/queries";
import { clearToken, getToken, setToken } from "#/api/token";
import type { Schedule } from "#/api/types";

import { ScheduleSettings } from "./ScheduleSettings";

// Product owner, 2026-12-09: a schedule of a destination without branches writes directly to it,
// so the schedule page names the destination instead of "Default branch".

const AT = "2026-12-01T10:00:00Z";
const schedule = {
  schedule_id: "s-1",
  name: "nightly",
  config_id: "to-pm",
  registry_version: 1,
  cron: "0 2 * * *",
  timezone: "UTC",
  operation: "sync",
  write_target: "default-branch",
  write_when_left_out: false,
  overlap_policy: "reject",
  start_late_by_at_most_seconds: 3600,
  state: "active",
  owner: "alice",
  prefect_synced: true,
  consecutive_failures: 0,
  created_at: AT,
  updated_at: AT,
} as unknown as Schedule;

function show(destination: Record<string, unknown> | null) {
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (path === "/configs/to-pm/versions/1" && destination)
      return Response.json({
        declared_content: { configuration: { source: { name: "infrahub" }, destination } },
      });
    return Response.json(
      { error: { status: 403, code: "forbidden", message: "forbidden" } },
      { status: 403 }
    );
  });
  setToken("browser-test-session");
  const root = createRootRoute({ component: () => <ScheduleSettings schedule={schedule} /> });
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
}

/** Waits until the read of the schedule's version has its answer, so the label is the final one. */
async function versionRead(status: "success" | "error") {
  const { queryKey } = configVersionQuery("to-pm", 1);
  await waitFor(() => expect(queryClient.getQueryState(queryKey)?.status).toBe(status));
}

afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("names a destination without branches that the schedule writes directly", async () => {
  show({ name: "peeringmanager", settings: { url: "https://demo.peering-manager.net" } });

  expect(await screen.findByText("Writes directly to Peering Manager")).toBeTruthy();
  expect(screen.queryByText("Default branch")).toBeNull();
});

it("keeps Default branch for Infrahub", async () => {
  show({ name: "infrahub", settings: { url: "http://infrahub-server:8000" } });
  await versionRead("success");

  expect(await screen.findByText("Default branch")).toBeTruthy();
  expect(screen.queryByText(/Writes directly/)).toBeNull();
});

it("keeps the stored write target when the version cannot be read", async () => {
  show(null);
  await versionRead("error");

  expect(await screen.findByText("Default branch")).toBeTruthy();
});
