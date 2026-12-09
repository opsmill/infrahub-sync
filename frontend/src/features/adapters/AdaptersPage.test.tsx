// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchClient } from "#/api/client";
import type { Adapter, AdapterAnswer, AdapterOrigin, AdapterSource } from "#/api/types";

import { AdaptersPage } from "./AdaptersPage";
import { AnswerSummary } from "./parts";
import { validateAdaptersSearch } from "./search";

const OPSMILL = "https://github.com/opsmill/infrahub-sync-adapters";
const ACME = "https://git.example.com/acme/adapters.git";
const AT = "2026-12-01T10:00:00Z";

function adapter(
  name: string,
  version: string,
  source: AdapterOrigin,
  configurations = 0,
  readyWorkers = 0
): Adapter {
  return {
    name,
    active: {
      version,
      sha256: "a".repeat(64),
      origin: "api",
      origin_text: "installed through the Sync API",
      source,
      supports_this_sync_version: true,
      activated_by: "alice",
      activated_at: AT,
      ready_workers: readyWorkers,
    },
    kept_versions: [version],
    configurations,
  };
}

const ADAPTERS: Adapter[] = [
  adapter(
    "netbox",
    "1.4.0",
    {
      kind: "adapter-source",
      adapter_source: "opsmill-infrahub-sync-adapters",
      address: OPSMILL,
      reference: "adapters/netbox/1.4.0",
      directory: "adapters/netbox",
      commit: "d".repeat(40),
    },
    40,
    2
  ),
  adapter(
    "peeringmanager",
    "2.3.0",
    {
      kind: "adapter-source",
      adapter_source: "acme-adapters",
      address: ACME,
      reference: "peeringmanager/v2.3.0",
      directory: "adapters/peeringmanager",
      commit: "e".repeat(40),
    },
    7,
    1
  ),
  adapter(
    "servicenow",
    "0.14.0-rc.3",
    {
      kind: "adapter-source",
      adapter_source: "acme-adapters",
      address: ACME,
      reference: "servicenow-cmdb/v0.14.0-rc.3",
      directory: "adapters/servicenow",
      commit: "c".repeat(40),
    },
    2
  ),
];

const source = (name: string, address: string, token_set: boolean): AdapterSource => ({
  name,
  address,
  token_set,
  created_by: "admin",
  created_at: AT,
  updated_by: null,
  updated_at: null,
});

const SOURCES: AdapterSource[] = [
  source("acme-adapters", ACME, true),
  source("opsmill-infrahub-sync-adapters", OPSMILL, false),
];

function answer(
  name: string,
  version: string,
  overrides: Partial<AdapterAnswer> = {}
): AdapterAnswer {
  return {
    adapter: { name, version, sha256: overrides.check ? null : "b".repeat(64) },
    previous_version: null,
    check: false,
    history_id: "hist-1",
    configurations_not_valid: [],
    summary: { validated: 0, not_valid: 0 },
    libraries_checked: true,
    ...overrides,
  };
}

const envelope = (
  code: string,
  status: number,
  message: string,
  details?: Record<string, unknown>
) => ({
  error: { code, status, message, ...(details ? { details } : {}) },
});

type Reply = { status: number; body?: unknown };
/** What the page passed to the fetch client: the parameters, the body and its serializer. */
interface Init {
  params: {
    path: Record<string, string>;
    query: Record<string, unknown>;
    header: Record<string, string>;
  };
  body: Record<string, unknown>;
  headers?: Record<string, string>;
  bodySerializer: (body: unknown) => unknown;
}
type Sent = { path: string; init: Init };

/** Answers of a mocked Sync API: the reads, and each POST in turn. */
function mockApi({
  administrator = true,
  permissions = administrator
    ? ["read-adapters", "manage-adapters", "manage-adapter-sources"]
    : ["read-adapters"],
  adapters = ADAPTERS,
  sources = SOURCES,
  sourcesFail = false,
}: {
  administrator?: boolean;
  permissions?: string[];
  adapters?: Adapter[];
  sources?: AdapterSource[];
  sourcesFail?: boolean;
} = {}) {
  // A saved adapter source is listed afterwards, as the Sync API does.
  const saved = [...sources];
  const replies: Reply[] = [];
  const posts: Sent[] = [];
  const gets: string[] = [];
  const answerOf = ({ status, body }: Reply) => ({
    data: status < 400 ? body : undefined,
    error: status >= 400 ? body : undefined,
    response: new Response(null, { status }),
  });
  vi.spyOn(fetchClient, "GET").mockImplementation((async (path: string) => {
    gets.push(path);
    if (path === "/me")
      return answerOf({
        status: 200,
        body: { name: "alice", administrator, permissions },
      });
    if (path === "/adapters")
      return answerOf({ status: 200, body: { items: adapters, next_cursor: null } });
    if (path === "/adapter-sources")
      return sourcesFail
        ? answerOf({ status: 500, body: envelope("internal-error", 500, "the store failed") })
        : answerOf({ status: 200, body: { items: saved } });
    throw new Error(`unexpected GET ${path}`);
  }) as never);
  vi.spyOn(fetchClient, "POST").mockImplementation((async (path: string, init: Init) => {
    posts.push({ path, init });
    const next = replies.shift();
    if (!next) throw new Error(`unexpected POST ${path}`);
    if (path === "/adapter-sources" && next.status === 201) saved.push(next.body as AdapterSource);
    return answerOf(next);
  }) as never);
  return { replies, posts, gets };
}

let router: ReturnType<typeof makeRouter>;

function makeRouter(url: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  return createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/adapters",
        validateSearch: validateAdaptersSearch,
        component: AdaptersPage,
      }),
      createRoute({ getParentRoute: () => root, path: "/configs/$configId" }),
    ]),
    history: createMemoryHistory({ initialEntries: [url] }),
  });
}

/**
 * Renders the page at `url` with a new query client, as a first visit or a reload does, and waits
 * for the adapters and, for an administrator, the saved adapter sources.
 */
async function show(url: string, { administrator = true } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  router = makeRouter(url);
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  await screen.findByRole("navigation", { name: "Where adapters come from" });
  await waitFor(() => expect(screen.queryByText("Loading the adapters")).toBeNull());
  if (administrator) await screen.findAllByText(/Git repository · (token set|public)/);
  return view;
}

const side = () => within(screen.getByRole("navigation", { name: "Where adapters come from" }));
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const search = () => router.state.location.search as Record<string, unknown>;
const keyOf = (sent: Sent) => sent.init.params.header["Idempotency-Key"] as string;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("AdaptersPage, install from an adapter source", () => {
  it("checks, then installs, with the answer of each request and no build to follow", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    api.replies.push({
      status: 200,
      body: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
    });
    press("Check");

    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    const [check] = api.posts;
    expect(check.path).toBe("/adapters/install/adapter-source");
    expect(check.init.body).toEqual({
      adapter_source: "acme-adapters",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: null,
      check: true,
    });
    expect(screen.queryByText("Waiting for a worker")).toBeNull();
    expect(search().build).toBeUndefined();

    type("Reason", "Racktables 2.1 fixes the rack units");
    api.replies.push({ status: 201, body: answer("acme-racktables", "2.1.0") });
    press("Install acme-racktables 2.1.0");

    await screen.findByText("acme-racktables 2.1.0 is active");
    const install = api.posts[1];
    expect(install.init.body).toEqual({
      adapter_source: "acme-adapters",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: "Racktables 2.1 fixes the rack units",
      check: false,
    });
    expect(keyOf(install)).not.toBe(keyOf(check));
    expect(api.gets.some((path) => path.startsWith("/adapter-builds"))).toBe(false);
    press("Done");
    await waitFor(() => expect(screen.queryByText("acme-racktables 2.1.0 is active")).toBeNull());
  });

  it("installs without a reason, which is optional, and sends null in its place", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    api.replies.push({ status: 201, body: answer("acme-racktables", "2.1.0") });
    press("Install without a check");

    await screen.findByText("acme-racktables 2.1.0 is active");
    expect(screen.queryByText("Type the reason for this install.")).toBeNull();
    const [install] = api.posts;
    expect(install.init.body).toEqual({
      adapter_source: "acme-adapters",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: null,
      check: false,
    });
  });

  it("installs after a check without a reason", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    api.replies.push({
      status: 200,
      body: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
    });
    press("Check");
    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    api.replies.push({ status: 201, body: answer("acme-racktables", "2.1.0") });
    press("Install acme-racktables 2.1.0");

    await screen.findByText("acme-racktables 2.1.0 is active");
    expect(api.posts[1].init.body).toMatchObject({ reason: null, check: false });
  });

  it("keeps the reason typed before a check for the install that follows", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    type("Reason", "Racktables 2.1 fixes the rack units");
    api.replies.push({
      status: 200,
      body: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
    });
    press("Check");
    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    api.replies.push({ status: 201, body: answer("acme-racktables", "2.1.0") });
    press("Install acme-racktables 2.1.0");

    await screen.findByText("acme-racktables 2.1.0 is active");
    expect(api.posts[0].init.body).toMatchObject({ reason: "Racktables 2.1 fixes the rack units" });
    expect(api.posts[1].init.body).toMatchObject({
      reason: "Racktables 2.1 fixes the rack units",
      check: false,
    });
  });

  it("starts the install after a new check with the reason of that check, for the same version", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");
    const checkWith = async (reason: string) => {
      press("Install from acme-adapters");
      type("Tag or commit", "racktables/v2.1.0");
      type("Directory", "adapters/racktables");
      const form = screen
        .getAllByLabelText("Reason")
        .find((input) => !input.closest('section[aria-label="Install answer"]'));
      fireEvent.change(form as HTMLElement, { target: { value: reason } });
      api.replies.push({
        status: 200,
        body: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
      });
      press("Check");
      await waitFor(() => expect(api.posts.at(-1)?.init.body).toMatchObject({ reason }));
      await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    };

    await checkWith("First reason");
    await checkWith("Second reason");
    const panel = within(screen.getByRole("region", { name: "Install answer" }));
    expect(panel.getByLabelText("Reason")).toHaveProperty("value", "Second reason");
    api.replies.push({ status: 201, body: answer("acme-racktables", "2.1.0") });
    press("Install acme-racktables 2.1.0");

    await screen.findByText("acme-racktables 2.1.0 is active");
    expect(api.posts[2].init.body).toMatchObject({ reason: "Second reason", check: false });
  });

  it("asks for the directory of the project, which the Sync API requires", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    press("Check");

    expect(
      screen.getByText("Type the directory of the adapter project, for example adapters/netbox.")
    ).toBeTruthy();
    expect(api.posts).toHaveLength(0);
  });
});

describe("AdaptersPage, add an adapter source", () => {
  it("fills in the name from the address, saves, then opens the install of the new source", async () => {
    const api = mockApi();
    await show("/adapters?entry=add");

    type("Repository address", "https://github.com/Acme/repo-x.git");
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("acme-repo-x");
    fireEvent.click(screen.getByLabelText("Public repository, no token"));
    api.replies.push({
      status: 201,
      body: source("acme-repo-x", "https://github.com/Acme/repo-x.git", false),
    });
    press("Save the source");

    await waitFor(() => expect(search().source).toBe("acme-repo-x"));
    expect(api.posts[0].path).toBe("/adapter-sources");
    expect(api.posts[0].init.body).toEqual({
      name: "acme-repo-x",
      address: "https://github.com/Acme/repo-x.git",
      token: null,
    });
    expect(await screen.findByLabelText("Tag or commit")).toBeTruthy();
    expect(screen.getByRole("heading", { name: /Install from acme-repo-x/ })).toBeTruthy();
  });

  it("sends the token of a private repository and clears it after a refusal", async () => {
    const api = mockApi();
    await show("/adapters?entry=add");

    type("Repository address", "https://git.example.com/acme/adapters.git");
    type("Name", "acme-adapters");
    type("Token", "glpat-0123456789");
    api.replies.push({
      status: 409,
      body: envelope("adapter-source-exists", 409, "an adapter source named acme-adapters exists"),
    });
    press("Save the source");

    // The name is taken in the list already: the page refuses it before any request.
    expect(screen.getByText("An adapter source named acme-adapters exists.")).toBeTruthy();
    expect(api.posts).toHaveLength(0);

    type("Name", "acme-private");
    type("Token", "glpat-0123456789");
    press("Save the source");

    await screen.findByText("An adapter source with this name exists");
    expect(api.posts[0].init.body.token).toBe("glpat-0123456789");
    expect((screen.getByLabelText("Token") as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain("glpat-0123456789");
  });

  it("adds the OpsMill repository in one press when no source has its address", async () => {
    const api = mockApi({ sources: [SOURCES[0]] });
    await show("/adapters?entry=add");

    api.replies.push({
      status: 201,
      body: source("opsmill-infrahub-sync-adapters", OPSMILL, false),
    });
    press("Add the OpsMill repository");

    await waitFor(() => expect(search().source).toBe("opsmill-infrahub-sync-adapters"));
    expect(api.posts[0].init.body).toEqual({
      name: "opsmill-infrahub-sync-adapters",
      address: OPSMILL,
      token: null,
    });
  });
});

describe("AdaptersPage, no entry for the Sync image", () => {
  it("lists no Sync image in the side column, and opens All adapters for entry=image", async () => {
    mockApi();
    await show("/adapters?entry=image");

    expect(
      side()
        .getByRole("button", { name: /^All adapters/ })
        .getAttribute("aria-current")
    ).toBe("true");
    expect(side().queryByRole("button", { name: /Sync image/ })).toBeNull();
    expect(screen.queryByText(/Sync image/)).toBeNull();
    expect(validateAdaptersSearch({ entry: "image" }).entry).toBeUndefined();
  });

  it("files every adapter under the adapter source of its active version", async () => {
    mockApi();
    await show("/adapters?source=opsmill-infrahub-sync-adapters");

    expect(screen.getByRole("button", { name: "Update netbox" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Update servicenow" })).toBeNull();
  });
});

describe("AdaptersPage, readiness", () => {
  it("shows on how many sync workers the active version is ready, in the line of the configurations", async () => {
    mockApi();
    await show("/adapters");

    const row = (name: string) =>
      screen.getByText(name, { selector: "span" }).closest("li")?.textContent ?? "";
    expect(row("netbox")).toContain("40 configurations · ready on 2 sync workers");
    expect(row("peeringmanager")).toContain("7 configurations · ready on 1 sync worker");
    expect(row("peeringmanager")).not.toContain("1 sync workers");
    // A version that no sync worker has ready yet says so: the first run installs it.
    expect(row("servicenow")).toContain("ready on 0 sync workers");
    expect(row("netbox")).not.toContain("pending");
  });

  it("shows a pending install of a listed version with its cause, in the same line (T257, T267)", async () => {
    const pending = {
      ...ADAPTERS[0],
      pending_install: {
        kind: "migration" as const,
        version: "1.6.0",
        tag: "netbox/v1.6.0",
        commit: "c".repeat(40),
        cause: "adapter-git-unavailable",
        recorded_at: "2026-12-07T09:00:00Z",
      },
    };
    mockApi({ adapters: [pending, ADAPTERS[1], ADAPTERS[2]] });
    await show("/adapters");

    const row = (name: string) =>
      screen.getByText(name, { selector: "span" }).closest("li")?.textContent ?? "";
    expect(row("netbox")).toContain(
      "ready on 2 sync workers · pending migration to 1.6.0: adapter-git-unavailable"
    );
    expect(row("peeringmanager")).not.toContain("pending");
  });
});

describe("AdaptersPage, no activation", () => {
  it("offers no control that makes an earlier version active, and sends nothing to an activation route", async () => {
    const earlier = { ...ADAPTERS[1], kept_versions: ["2.3.0", "2.2.0", "2.1.0"] };
    const api = mockApi({ adapters: [ADAPTERS[0], earlier, ADAPTERS[2]] });
    await show("/adapters");

    const names = screen.getAllByRole("button").map((button) => button.textContent ?? "");
    expect(names.filter((name) => /activ|roll ?back|make .* active/i.test(name))).toEqual([]);
    expect(screen.queryByRole("button", { name: /activ/i })).toBeNull();
    expect(api.posts.filter((sent) => sent.path.includes("activate"))).toEqual([]);
  });
});

describe("AdaptersPage, update of a row", () => {
  it("fills in the source, the directory and the tag up to the version", async () => {
    const api = mockApi();
    await show("/adapters");

    press("Update servicenow");
    expect((screen.getByLabelText("Tag or commit") as HTMLInputElement).value).toBe(
      "servicenow-cmdb/v"
    );
    expect((screen.getByLabelText("Directory") as HTMLInputElement).value).toBe(
      "adapters/servicenow"
    );
    press("Check");
    expect(screen.getByText("Type the version after servicenow-cmdb/v.")).toBeTruthy();
    expect(api.posts).toHaveLength(0);

    type("Tag or commit", "servicenow-cmdb/v0.15.0");
    api.replies.push({
      status: 200,
      body: answer("servicenow", "0.15.0", {
        check: true,
        history_id: null,
        previous_version: "0.14.0-rc.3",
      }),
    });
    press("Check");

    await screen.findByText("Check passed: servicenow 0.15.0 can be installed");
    expect(api.posts[0].init.body).toMatchObject({
      adapter_source: "acme-adapters",
      reference: "servicenow-cmdb/v0.15.0",
      directory: "adapters/servicenow",
    });
  });

  it("updates an adapter of the OpsMill repository from the same repository at adapters/<name>/", async () => {
    mockApi();
    await show("/adapters?source=opsmill-infrahub-sync-adapters");

    press("Update netbox");
    expect((screen.getByLabelText("Tag or commit") as HTMLInputElement).value).toBe(
      "adapters/netbox/"
    );
    expect((screen.getByLabelText("Directory") as HTMLInputElement).value).toBe("adapters/netbox");
  });

  it("cancels with Escape and returns the focus to Update", async () => {
    mockApi();
    await show("/adapters");

    const update = screen.getByRole("button", { name: "Update servicenow" });
    fireEvent.click(update);
    const tag = screen.getByLabelText("Tag or commit");
    expect(tag.closest("section")?.contains(document.activeElement)).toBe(true);
    fireEvent.keyDown(tag, { key: "Escape" });

    expect(screen.queryByLabelText("Tag or commit")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(update));
  });
});

describe("AdaptersPage, no install of a .zip file", () => {
  it("offers no drop area and no Uploaded files entry, and opens All adapters for entry=files", async () => {
    const api = mockApi();
    await show("/adapters?entry=files");

    expect(
      side()
        .getByRole("button", { name: /^All adapters/ })
        .getAttribute("aria-current")
    ).toBe("true");
    expect(side().queryByRole("button", { name: /Uploaded files/ })).toBeNull();
    expect(screen.queryByTestId("zip-input")).toBeNull();
    expect(screen.queryByText(/\.zip/)).toBeNull();
    expect(screen.queryByText(/prebuilt/i)).toBeNull();
    expect(api.posts).toHaveLength(0);
  });

  it.each([
    "netbox",
    "servicenow",
  ])("updates %s from a repository only, with no .zip and no release file", async (name) => {
    mockApi();
    await show("/adapters");

    press(`Update ${name}`);
    expect(screen.queryByRole("radiogroup", { name: "Update from" })).toBeNull();
    expect(screen.queryByText("From a .zip file")).toBeNull();
    expect(screen.queryByText("Use the release file instead")).toBeNull();
    expect(screen.queryByText(/Drop the .*here, or/)).toBeNull();
    expect(screen.queryByTestId("zip-input")).toBeNull();
    expect(screen.getByLabelText("Tag or commit")).toBeTruthy();
  });

  it("says that a version was already active, and nothing about a reserved name", () => {
    render(
      <AnswerSummary
        answer={answer("netbox", "1.5.0", { history_id: null, previous_version: "1.5.0" })}
      />
    );

    expect(screen.getByText("netbox 1.5.0 was already active")).toBeTruthy();
    expect(screen.getByText("Nothing changed.")).toBeTruthy();
    expect(screen.queryByText(/reserved name/)).toBeNull();
  });
});

describe("AdaptersPage, install answers", () => {
  /** Opens the install of acme-adapters and sends an install without a check. */
  async function installRacktables(api: ReturnType<typeof mockApi>, reply: Reply) {
    await show("/adapters?source=acme-adapters");
    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    type("Reason", "Racktables 2.1 fixes the rack units");
    api.replies.push(reply);
    press("Install without a check");
  }

  it("shows a refused check next to the form, which stays open to change the tag", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");
    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    api.replies.push({
      status: 422,
      body: envelope(
        "adapter-source-lock-missing",
        422,
        "the project holds no uv.lock. Run uv lock in the project and commit the lock."
      ),
    });
    press("Check");

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/The project holds no uv.lock/)).toBeTruthy();
    expect((screen.getByLabelText("Tag or commit") as HTMLInputElement).value).toBe(
      "racktables/v2.1.0"
    );
  });

  it.each([
    ["adapter-git-unavailable", "The repository did not answer"],
    ["adapter-package-index-unavailable", "The package index did not answer"],
  ])("says when %s answers 502", async (code, title) => {
    const api = mockApi();
    await installRacktables(api, {
      status: 502,
      body: envelope(code, 502, "the request did not reach the server in time"),
    });

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(title)).toBeTruthy();
  });

  it("says that the version was already active when the install answers 200", async () => {
    const api = mockApi();
    await installRacktables(api, {
      status: 200,
      body: answer("acme-racktables", "2.1.0", { history_id: null, previous_version: "2.1.0" }),
    });

    await screen.findByText("acme-racktables 2.1.0 was already active");
    expect(screen.getByText("Nothing changed.")).toBeTruthy();
  });

  it("lists the configurations that are not valid with the new version", async () => {
    const api = mockApi();
    await installRacktables(api, {
      status: 201,
      body: answer("acme-racktables", "2.1.0", {
        previous_version: "2.0.0",
        summary: { validated: 40, not_valid: 1 },
        configurations_not_valid: [
          {
            config_id: "cfg-1",
            name: "netbox-lab",
            versions: [
              {
                registry_version: 3,
                latest: true,
                schedules: [{ schedule_id: "s-1", name: "nightly" }],
              },
            ],
            findings: [
              {
                registry_version: 3,
                severity: "error",
                code: "unknown-setting",
                location: "/configuration/source/settings/x",
              },
            ],
          },
        ],
      }),
    });

    await screen.findByText("1 of 40 configurations are not valid with acme-racktables 2.1.0");
    const link = screen.getByRole("link", { name: "netbox-lab" });
    expect(link.getAttribute("href")).toBe("/configs/cfg-1");
    expect(screen.getByText("version 3 (latest), used by nightly")).toBeTruthy();
    expect(screen.getByText("unknown-setting at /configuration/source/settings/x")).toBeTruthy();
  });

  it("reads no build job for a former link that names one", async () => {
    const api = mockApi();
    await show("/adapters?build=job-1");

    expect(screen.queryByRole("region", { name: "Build job" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Install answer" })).toBeNull();
    expect(api.gets.some((path) => path.startsWith("/adapter-builds"))).toBe(false);
  });
});

describe("AdaptersPage, the adapter sources cannot be read", () => {
  it("says so to an administrator and offers no install", async () => {
    mockApi({ sourcesFail: true });
    await show("/adapters?source=acme-adapters", { administrator: false });

    await screen.findByText("The adapter sources cannot be read");
    expect(screen.queryByRole("button", { name: /^Install from/ })).toBeNull();
  });
});

describe("AdaptersPage, another account", () => {
  it("views the list and the sources of the active versions, with no control", async () => {
    const api = mockApi({ administrator: false, permissions: ["read-adapters"] });
    await show("/adapters", { administrator: false });

    expect(screen.getByText("Ask an Adapter Manager to install an adapter version.")).toBeTruthy();
    expect(side().getByRole("button", { name: /^acme-adapters/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Update/ })).toBeNull();
    expect(side().queryByRole("button", { name: /Add a source/ })).toBeNull();

    fireEvent.click(side().getByRole("button", { name: /^acme-adapters/ }));
    await waitFor(() => expect(search().source).toBe("acme-adapters"));
    expect(screen.queryByRole("button", { name: /^Install from/ })).toBeNull();

    expect(side().queryByRole("button", { name: /Uploaded files/ })).toBeNull();
    expect(api.gets).not.toContain("/adapter-sources");
  });
});

it("lets an Adapter Manager update installed software without offering source administration", async () => {
  const api = mockApi({
    administrator: false,
    permissions: ["read-adapters", "manage-adapters"],
  });
  await show("/adapters?entry=add", { administrator: false });
  fireEvent.click(await screen.findByRole("button", { name: "Update netbox" }));
  expect(screen.queryByRole("button", { name: "Add the OpsMill repository" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Add a source" })).toBeNull();
  press("Install from a saved source");
  expect(await screen.findByLabelText("Adapter source name")).toBeTruthy();
  expect(api.gets).not.toContain("/adapter-sources");
});
