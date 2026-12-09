// @vitest-environment jsdom
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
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
import type { Plan, Run } from "#/api/types";
import { describeSystem } from "#/domain/systems";

import { ApplyDialog, CancelDialog, ResumeDialog } from "./RunActions";

// The product owner's decision of 2026-12-09: a destination without branches (any adapter but
// `infrahub`) asks for no typed confirmation in the Apply and Resume dialogs, as the CLI's `apply`
// and `runs resume` take only the run and the checksum. Infrahub keeps the typed branch.

const PEERING_MANAGER = {
  name: "peeringmanager",
  settings: { url: "https://demo.peering-manager.net" },
};
const INFRAHUB = { name: "infrahub", settings: { url: "http://infrahub-server:8000" } };

const at = "2026-12-09T13:41:00Z";
const run = {
  run_id: "run-1",
  config_id: "to-peering-manager",
  registry_version: 1,
  configuration_reference: "to-peering-manager",
  actor: "alice",
  trigger_type: "manual",
  schedule_id: null,
  started_at: at,
  finished_at: at,
  operation: "plan",
  phase: "planned",
  outcome: "planned",
  destination_branch: null,
  audit_links: [],
  results: {},
  artifact_refs: [],
  summary: { by_action: { update: 2 } },
} as unknown as Run;

const plan = (leftOut = 0) =>
  ({
    checksum: "a".repeat(64),
    checksum_ok: true,
    destination_branch: null,
    lineage: null,
    operations: [],
    verification_notes: [],
    summary: { by_action: { update: 2 }, deletes_not_executed: 0, left_out: leftOut },
  }) as unknown as Plan;

let posted: { path: string; body: Record<string, unknown> }[] = [];

function open(destination: typeof PEERING_MANAGER, dialog: ReactNode) {
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  posted = [];
  const config = { config_id: "to-peering-manager", name: "to-peering-manager", latest_version: 1 };
  const endpoints: Record<string, unknown> = {
    "/runs/run-1": { run, orchestration: [], apply_progress: null },
    "/runs": { items: [run] },
    "/configs/to-peering-manager": config,
    "/configs/to-peering-manager/versions/1": {
      declared_content: { configuration: { source: { name: "infrahub" }, destination } },
    },
  };
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    if (request.method === "POST") {
      posted.push({ path, body: await request.json() });
      return Response.json({ run }, { status: 202 });
    }
    if (!(path in endpoints)) throw new Error(`Unexpected GET ${path}`);
    return Response.json(endpoints[path]);
  });
  setToken("browser-test-session");
  const root = createRootRoute({ component: () => dialog });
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

afterEach(() => {
  cleanup();
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("applies to a destination without branches with no typed confirmation and no branch", async () => {
  open(PEERING_MANAGER, <ApplyDialog run={run} plan={plan()} onClose={vi.fn()} />);

  const dialog = await screen.findByRole("dialog", { name: "Apply 2 changes to Peering Manager" });
  expect(dialog.textContent).toContain("demo.peering-manager.net");
  expect(screen.queryByLabelText(/to confirm/)).toBeNull();
  expect(dialog.textContent).not.toMatch(/branch/i);
  const apply = screen.getByRole("button", { name: "Apply 2 changes" });
  await waitFor(() => expect(apply.hasAttribute("disabled")).toBe(false));

  fireEvent.click(apply);

  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].path).toBe("/runs/run-1/apply");
  expect(posted[0].body.branch).toBeNull();
});

it("keeps an apply to a destination without branches blocked by unconfirmed left-out records", async () => {
  open(PEERING_MANAGER, <ApplyDialog run={run} plan={plan(3)} onClose={vi.fn()} />);

  await screen.findByRole("dialog", { name: "Apply 2 changes to Peering Manager" });

  const apply = screen.getByRole("button", { name: "Apply 2 changes" });
  expect(apply.hasAttribute("disabled") || apply.getAttribute("aria-disabled") === "true").toBe(
    true
  );
});

it("asks to type the branch before an apply to Infrahub", async () => {
  open(INFRAHUB, <ApplyDialog run={run} plan={plan()} onClose={vi.fn()} />);

  await screen.findByRole("dialog", { name: "Apply 2 changes to main" });
  const field = await screen.findByLabelText(/to confirm/);
  const apply = screen.getByRole("button", { name: "Apply 2 changes" });
  fireEvent.click(apply);
  expect(posted).toHaveLength(0);

  fireEvent.change(field, { target: { value: "main" } });
  fireEvent.click(apply);

  await waitFor(() => expect(posted).toHaveLength(1));
});

it("resumes into a destination without branches with no typed confirmation", async () => {
  open(
    PEERING_MANAGER,
    <ResumeDialog
      run={run}
      plan={plan()}
      destination={describeSystem(PEERING_MANAGER)}
      onClose={vi.fn()}
    />
  );

  const dialog = await screen.findByRole("dialog", {
    name: "Resume the apply to Peering Manager",
  });
  expect(screen.queryByLabelText(/to confirm/)).toBeNull();
  expect(dialog.textContent).not.toMatch(/branch/i);

  fireEvent.click(screen.getByRole("button", { name: "Resume the apply" }));

  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].path).toBe("/runs/run-1/resume");
});

it("asks to type the branch before a resume into Infrahub, also when the run records none", async () => {
  open(
    INFRAHUB,
    <ResumeDialog
      run={run}
      plan={plan()}
      writesTo="main"
      destination={describeSystem(INFRAHUB)}
      onClose={vi.fn()}
    />
  );

  await screen.findByRole("dialog", { name: "Resume the apply to main" });
  const resume = screen.getByRole("button", { name: "Resume the apply" });
  fireEvent.click(resume);
  expect(posted).toHaveLength(0);

  fireEvent.change(screen.getByLabelText(/to confirm/), { target: { value: "main" } });
  fireEvent.click(resume);

  await waitFor(() => expect(posted).toHaveLength(1));
});

it("names a destination without branches in the notice of a write that is cancelled", async () => {
  open(
    PEERING_MANAGER,
    <CancelDialog
      run={run}
      entry={{ purpose: "apply", flow_run_id: "f-1" } as never}
      destination={describeSystem(PEERING_MANAGER)}
      onClose={vi.fn()}
    />
  );

  const dialog = await screen.findByRole("dialog", { name: "Cancel the apply in progress" });
  expect(dialog.textContent).toContain("may already be writing to Peering Manager");
  expect(dialog.textContent).not.toMatch(/branch/i);
});
