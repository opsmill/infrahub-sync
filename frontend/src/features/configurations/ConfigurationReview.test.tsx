// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
import { credentialsQuery, meQuery } from "#/api/queries";
import { clearToken, getToken, setToken } from "#/api/token";
import type { ConfigurationCheck, DeclaredContent } from "#/api/types";
import { ConfigurationRegistration, ValidationResult } from "./ConfigurationReview";
import { CredentialRefusal, useRecheckOnCredentialChange } from "./CredentialRefusal";

const content = {
  configuration: {
    name: "from-aci",
    source: { name: "aci", credential: "apic-account" },
    destination: { name: "infrahub", credential: "infrahub-token" },
  },
} as unknown as DeclaredContent;

const check = {
  destination_read: "read",
  total_findings: 2,
  findings: [
    {
      code: "credential-not-found",
      severity: "error",
      location: "/configuration/source/credential",
      message: "source names the stored credential 'apic-account', which does not exist",
    },
    {
      code: "missing-mapping",
      severity: "error",
      location: "/configuration/schema_mapping",
      message: "no kind is mapped",
    },
  ],
} as unknown as ConfigurationCheck;

/** Renders inside a router with a `/credentials` route, as the signed-in account given. */
async function show(node: ReactNode, { canManageCredentials }: { canManageCredentials: boolean }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  client.setQueryData(meQuery().queryKey, {
    administrator: false,
    permissions: canManageCredentials ? ["manage-credentials"] : [],
  } as never);
  client.setQueryData(credentialsQuery().queryKey, []);
  const root = createRootRoute({ component: () => node });
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({ getParentRoute: () => root, path: "/" }),
      createRoute({ getParentRoute: () => root, path: "/credentials" }),
    ]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  await waitFor(() =>
    expect(document.querySelector('[role="status"], [role="alert"]')).not.toBeNull()
  );
}

const result = (locked: boolean, onRetry = vi.fn()) => (
  <ValidationResult
    check={check}
    content={content}
    kind="findings"
    branch="main"
    validating={false}
    failed={false}
    locked={locked}
    onRetry={onRetry}
  />
);

afterEach(cleanup);

describe("ValidationResult with a finding about a stored credential", () => {
  it("shows a Credential Manager the link that opens the create form for the credential", async () => {
    await show(result(false), { canManageCredentials: true });

    const link = screen.getByRole("link", { name: /Create credential apic-account/ });
    expect(link.getAttribute("href")).toBe("/credentials?new=apic-account");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });

  it("tells another account to ask a Credential Manager", async () => {
    await show(result(false), { canManageCredentials: false });

    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText(/Ask a Credential Manager to create the credential/)).toBeTruthy();
  });

  it("runs the check again when Validate again is pressed", async () => {
    const onRetry = vi.fn();
    await show(result(false, onRetry), { canManageCredentials: true });

    fireEvent.click(screen.getByRole("button", { name: "Validate again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("does not offer Validate again once the registration is sent", async () => {
    await show(result(true), { canManageCredentials: true });

    expect(screen.queryByRole("button", { name: "Validate again" })).toBeNull();
  });

  it("does not offer Validate again when no finding is about a stored credential", async () => {
    const other = { ...check, total_findings: 1, findings: check.findings.slice(1) };
    await show(
      <ValidationResult
        check={other}
        content={content}
        kind="findings"
        branch="main"
        validating={false}
        failed={false}
        locked={false}
        onRetry={vi.fn()}
      />,
      { canManageCredentials: true }
    );

    expect(screen.queryByRole("button", { name: "Validate again" })).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("CredentialRefusal", () => {
  const error = {
    error: {
      code: "configs-validation",
      reason: "credential-method-unknown",
      status: 422,
      message: "refused",
    },
  };

  it("offers a remedy for a missing credential and none for an unknown auth_method", async () => {
    await show(
      <CredentialRefusal
        error={error}
        findings={[
          { block: "source", name: "apic-account", code: "credential-method-unknown", fields: [] },
          {
            block: "destination",
            name: "infrahub-token",
            code: "credential-field-missing",
            fields: ["token"],
          },
        ]}
      />,
      { canManageCredentials: true }
    );

    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0].getAttribute("href")).toBe("/credentials?value=infrahub-token");
    const notice = screen.getByRole("alert").textContent ?? "";
    expect(notice).toContain("does not accept the auth_method that the sync configuration sets");
    expect(notice).toContain("lacks a token.");
    expect(notice).toContain("Correct the sync configuration, then add it again.");
    expect(notice).not.toContain("Press Register again");
  });
});

describe("useRecheckOnCredentialChange", () => {
  const stored = (revision?: number) =>
    revision === undefined
      ? []
      : [
          {
            name: "apic-account",
            revision,
            updated_at: "2026-11-25T10:00:00Z",
            fields: ["username"],
          },
        ];

  function watch(initial: { paused: boolean; findings: ConfigurationCheck["findings"] }) {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(credentialsQuery().queryKey, stored() as never);
    const onRecheck = vi.fn();
    const hook = renderHook(
      (props: typeof initial) => useRecheckOnCredentialChange({ ...props, content, onRecheck }),
      {
        initialProps: initial,
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      }
    );
    /** Stores the credential with this revision, and waits until the hook has read it. */
    const store = async (revision?: number) => {
      await act(async () => {
        client.setQueryData(credentialsQuery().queryKey, stored(revision) as never);
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
    };
    return { onRecheck, store, ...hook };
  }

  it("does not run the check for the state that the check found", async () => {
    const { onRecheck } = watch({ paused: false, findings: check.findings });
    expect(onRecheck).not.toHaveBeenCalled();
  });

  it("runs the check once when the credential of a finding is created", async () => {
    const { onRecheck, store } = watch({ paused: false, findings: check.findings });
    await store(1);
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it("runs the check again when the credential gets a new value", async () => {
    const { onRecheck, store } = watch({ paused: false, findings: check.findings });
    await store(1);
    await store(2);
    expect(onRecheck).toHaveBeenCalledTimes(2);
  });

  it("waits while a check runs or the registration is sent", async () => {
    const { onRecheck, store } = watch({ paused: true, findings: check.findings });
    await store(1);
    expect(onRecheck).not.toHaveBeenCalled();
  });

  it("takes the state of a new check as the new starting point", async () => {
    const { onRecheck, store, rerender } = watch({ paused: false, findings: check.findings });
    await store(1);
    rerender({ paused: false, findings: [...check.findings] });
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it("does nothing when no finding is about a stored credential", async () => {
    const { onRecheck, store } = watch({ paused: false, findings: check.findings.slice(1) });
    await store(1);
    expect(onRecheck).not.toHaveBeenCalled();
  });
});

describe("ConfigurationRegistration when the account loses the Configuration Manager role", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("closes the review, says why, and does not reopen it when the role is granted again", async () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    // The review's requests stay unanswered; the test is about the review step itself.
    vi.stubGlobal("fetch", () => new Promise(() => {}));
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    const publisher = { administrator: false, permissions: ["manage-configurations"] } as never;
    client.setQueryData(meQuery().queryKey, publisher);
    render(
      <QueryClientProvider client={client}>
        <ConfigurationRegistration
          action="Register a configuration"
          target={{ kind: "configuration" }}
        />
      </QueryClientProvider>
    );
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!input) throw new Error("no file input");
    fireEvent.change(input, {
      target: { files: [new File(["name: inventory"], "inventory.yml")] },
    });
    await screen.findByRole("dialog");

    act(() =>
      client.setQueryData(meQuery().queryKey, { administrator: false, permissions: [] } as never)
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("alert").textContent).toContain(
      "Publishing requires the Configuration Manager role."
    );

    act(() => client.setQueryData(meQuery().queryKey, publisher));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("ValidationResult while a destination check job has not ended", () => {
  it("shows what the job is waiting for instead of the validating text", () => {
    render(
      <ValidationResult
        branch="main"
        validating
        pendingText="Reading the destination schema…"
        failed={false}
        locked={false}
        onRetry={vi.fn()}
      />
    );

    expect(screen.getByText("Reading the destination schema…")).toBeTruthy();
    expect(screen.queryByText(/Validating against branch/)).toBeNull();
  });

  it("shows why a failed job failed, with Validate again", async () => {
    await show(
      <ValidationResult
        branch="main"
        validating={false}
        failed
        failedText="the sync worker could not load the destination adapter of the configuration"
        locked={false}
        onRetry={vi.fn()}
      />,
      { canManageCredentials: false }
    );

    expect(screen.getByRole("alert").textContent).toContain(
      "could not load the destination adapter"
    );
    expect(screen.getByRole("button", { name: "Validate again" })).toBeTruthy();
  });
});

describe("ConfigurationRegistration with a destination check job", () => {
  afterEach(() => {
    clearToken(getToken());
    vi.unstubAllGlobals();
  });

  it("shows the queued and running job, then the result that the worker recorded", async () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    const declared = {
      format_version: 1,
      configuration: {
        name: "inventory",
        source: { name: "netbox", settings: {} },
        destination: { name: "infrahub", settings: { branch: "main" } },
        schema_mapping: [],
      },
    };
    const page = {
      configuration_checksum: "a".repeat(64),
      name: "inventory",
      declared_content: declared,
      destination_schema_fingerprint: null,
      findings: [],
      offset: 0,
      limit: 256,
      total_findings: 0,
      next_offset: null,
    };
    const checkId = `chk-${"e".repeat(32)}`;
    const states = [
      {
        check_id: checkId,
        state: "queued",
        created_at: "2026-12-08T10:00:00Z",
        worker_seen: false,
      },
      {
        check_id: checkId,
        state: "running",
        created_at: "2026-12-08T10:00:00Z",
        claimed_at: "2026-12-08T10:00:01Z",
      },
      {
        check_id: checkId,
        state: "done",
        created_at: "2026-12-08T10:00:00Z",
        configuration_check: {
          ...page,
          destination_read: "read",
          destination_schema_fingerprint: "f".repeat(64),
        },
      },
    ];
    const answer = (status: number, body: unknown) =>
      Promise.resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        })
      );
    vi.stubGlobal("fetch", (request: Request) => {
      const url = new URL(request.url, "http://sync.test");
      if (request.method === "POST" && url.pathname === "/api/configs/validate") {
        return url.searchParams.has("branch")
          ? answer(202, { ...page, check_id: checkId, state: "queued" })
          : answer(200, { ...page, destination_read: "not_requested" });
      }
      if (url.pathname === `/api/configs/checks/${checkId}`) {
        return answer(200, states.length > 1 ? states.shift() : states[0]);
      }
      if (url.pathname === "/api/configs") return answer(200, { items: [], next_cursor: null });
      return new Promise(() => {});
    });
    setToken("browser-test-session");
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(meQuery().queryKey, {
      administrator: false,
      permissions: ["manage-configurations"],
    } as never);
    render(
      <QueryClientProvider client={client}>
        <ConfigurationRegistration
          action="Register a configuration"
          target={{ kind: "configuration" }}
        />
      </QueryClientProvider>
    );
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!input) throw new Error("no file input");
    fireEvent.change(input, {
      target: { files: [new File([JSON.stringify(declared)], "inventory.json")] },
    });

    expect(
      await screen.findByText("Waiting for a sync worker. No sync worker has taken the check yet.")
    ).toBeTruthy();
    expect(
      await screen.findByText("Reading the destination schema…", {}, { timeout: 3000 })
    ).toBeTruthy();
    expect(
      await screen.findByText("Valid against branch main", {}, { timeout: 3000 })
    ).toBeTruthy();
  }, 10_000);
});

describe("ConfigurationRegistration and the limit on destination checks", () => {
  const declared = {
    format_version: 1,
    configuration: {
      name: "inventory",
      source: { name: "netbox", settings: {} },
      destination: { name: "infrahub", settings: { branch: "main" } },
      schema_mapping: [],
    },
  };
  const page = {
    configuration_checksum: "a".repeat(64),
    name: "inventory",
    declared_content: declared,
    destination_read: "not_requested",
    destination_schema_fingerprint: null,
    findings: [],
    offset: 0,
    limit: 256,
    total_findings: 0,
    next_offset: null,
  };
  const checkId = `chk-${"d".repeat(32)}`;
  const accepted = () =>
    Response.json({ ...page, check_id: checkId, state: "queued" }, { status: 202 });
  const refused = () =>
    Response.json(
      {
        error: {
          code: "destination-check-limit",
          message: "text of the Sync API",
          status: 429,
          details: { limit: 5 },
        },
      },
      { status: 429 }
    );

  /**
   * Drops a file with the query client of the application, so its retry rules apply. Each
   * destination check gets the next answer, then `accepted`; no check ends. Returns the branches
   * of the destination checks that the page asked for.
   */
  function review(...answers: (() => Response)[]): (string | null)[] {
    const branches: (string | null)[] = [];
    vi.stubGlobal("fetch", async (request: Request) => {
      const url = new URL(request.url);
      if (request.method === "POST" && url.pathname === "/api/configs/validate") {
        if (!url.searchParams.has("branch")) return Response.json(page);
        branches.push(url.searchParams.get("branch"));
        return (answers.shift() ?? accepted)();
      }
      if (url.pathname === `/api/configs/checks/${checkId}`) {
        return Response.json({
          check_id: checkId,
          state: "queued",
          created_at: "2026-12-08T10:00:00Z",
          worker_seen: true,
        });
      }
      if (url.pathname === "/api/configs") return Response.json({ items: [], next_cursor: null });
      return new Promise<Response>(() => {});
    });
    setToken("browser-test-session");
    queryClient.setQueryData(meQuery().queryKey, {
      administrator: false,
      permissions: ["manage-configurations"],
    } as never);
    render(
      <QueryClientProvider client={queryClient}>
        <ConfigurationRegistration
          action="Register a configuration"
          target={{ kind: "configuration" }}
        />
      </QueryClientProvider>
    );
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!input) throw new Error("no file input");
    fireEvent.change(input, {
      target: { files: [new File([JSON.stringify(declared)], "inventory.json")] },
    });
    return branches;
  }

  const wait = (milliseconds: number) =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(milliseconds);
    });

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
  });

  afterEach(() => {
    cleanup();
    clearToken(getToken());
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("says why the check was refused, and sends it again only after Validate again", async () => {
    const branches = review(refused);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      "Your account already has 5 destination checks that have not ended."
    );
    expect(alert.textContent).toContain("Wait for one to end, then press Validate again.");
    expect(alert.textContent).not.toContain("text of the Sync API");
    await wait(60_000);
    expect(branches).toEqual(["main"]);

    fireEvent.click(screen.getByRole("button", { name: "Validate again" }));

    expect(await screen.findByText("Waiting for a sync worker…")).toBeTruthy();
    expect(branches).toEqual(["main", "main"]);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("starts one check for a branch typed with a second between two keys", async () => {
    const branches = review();
    await screen.findByText("Waiting for a sync worker…");
    const field = screen.getByLabelText<HTMLInputElement>("Validation branch");

    for (const typed of ["r", "re", "rev", "revi", "revie", "review"]) {
      fireEvent.change(field, { target: { value: typed } });
      await wait(1000);
    }
    expect(branches).toEqual(["main"]);

    await wait(1000);
    expect(branches).toEqual(["main", "review"]);
  });
});

describe("ConfigurationRegistration with a destination without branches", () => {
  afterEach(() => {
    clearToken(getToken());
    vi.unstubAllGlobals();
  });

  it("asks for the destination check with destination=true and no branch", async () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    const declared = {
      format_version: 1,
      configuration: {
        name: "peering",
        source: { name: "infrahub", settings: {} },
        destination: { name: "peeringmanager", settings: { url: "https://pm.example" } },
        schema_mapping: [],
      },
    };
    const page = {
      configuration_checksum: "b".repeat(64),
      name: "peering",
      declared_content: declared,
      destination_read: "not_requested",
      destination_schema_fingerprint: null,
      findings: [],
      offset: 0,
      limit: 256,
      total_findings: 0,
      next_offset: null,
    };
    const checks: URLSearchParams[] = [];
    vi.stubGlobal("fetch", async (request: Request) => {
      const url = new URL(request.url);
      if (request.method === "POST" && url.pathname === "/api/configs/validate") {
        checks.push(url.searchParams);
        return checks.length === 1
          ? Response.json(page)
          : Response.json(
              { ...page, check_id: `chk-${"f".repeat(32)}`, state: "queued" },
              { status: 202 }
            );
      }
      if (url.pathname.startsWith("/api/configs/checks/")) {
        return Response.json({
          check_id: `chk-${"f".repeat(32)}`,
          state: "queued",
          created_at: "2026-12-08T10:00:00Z",
          worker_seen: true,
        });
      }
      if (url.pathname === "/api/configs") return Response.json({ items: [], next_cursor: null });
      return new Promise<Response>(() => {});
    });
    setToken("browser-test-session");
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(meQuery().queryKey, {
      administrator: false,
      permissions: ["manage-configurations"],
    } as never);
    render(
      <QueryClientProvider client={client}>
        <ConfigurationRegistration
          action="Register a configuration"
          target={{ kind: "configuration" }}
        />
      </QueryClientProvider>
    );
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!input) throw new Error("no file input");
    fireEvent.change(input, {
      target: { files: [new File([JSON.stringify(declared)], "peering.json")] },
    });

    expect(await screen.findByText("Waiting for a sync worker…")).toBeTruthy();
    expect(checks[1].get("destination")).toBe("true");
    expect(checks[1].has("branch")).toBe(false);
    // Spec 036, FR-012: a destination without branches has no branch to type.
    expect(screen.queryByLabelText("Validation branch")).toBeNull();
    expect(screen.queryByText(/branch/i)).toBeNull();
  });
});

describe("ValidationResult of a destination without branches", () => {
  it("names the destination and no branch while it validates", () => {
    render(<ValidationResult validating failed={false} locked={false} onRetry={vi.fn()} />);

    expect(screen.getByText("Validating against the destination…")).toBeTruthy();
  });

  it("names the destination and no branch for a valid sync configuration", () => {
    render(
      <ValidationResult
        check={{ ...check, total_findings: 0, findings: [] }}
        content={content}
        kind="valid"
        validating={false}
        failed={false}
        locked={false}
        onRetry={vi.fn()}
      />
    );

    expect(screen.getByText("Valid against the destination")).toBeTruthy();
  });

  it("names the destination and no branch above the findings", async () => {
    await show(
      <ValidationResult
        check={check}
        content={content}
        kind="findings"
        validating={false}
        failed={false}
        locked={false}
        onRetry={vi.fn()}
      />,
      { canManageCredentials: false }
    );

    expect(screen.getByText("2 findings against the destination")).toBeTruthy();
    expect(screen.queryByText(/branch/)).toBeNull();
  });
});
