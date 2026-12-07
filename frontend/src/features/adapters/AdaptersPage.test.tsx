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
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchClient } from "#/api/client";
import type { Adapter, AdapterAnswer, AdapterOrigin, AdapterSource, BuildJob } from "#/api/types";
import { CHECK_REASON } from "#/domain/adapters";
import { buildZip } from "#/test/build-zip";

import { AdaptersPage } from "./AdaptersPage";
import { AnswerSummary } from "./parts";
import { validateAdaptersSearch } from "./search";

const OPSMILL = "https://github.com/opsmill/infrahub-sync";
const ACME = "https://git.example.com/acme/adapters.git";
const AT = "2026-12-01T10:00:00Z";

function adapter(
  name: string,
  version: string,
  source: AdapterOrigin,
  configurations = 0
): Adapter {
  return {
    name,
    active: {
      version,
      sha256: "a".repeat(64),
      origin: source.kind === "image" ? "image" : "api",
      origin_text:
        source.kind === "image" ? "from the Sync image" : "installed by an administrator",
      source,
      supports_this_sync_version: true,
      activated_by: source.kind === "image" ? "Sync (start)" : "alice",
      activated_at: AT,
      reserved_name_override: false,
    },
    kept_versions: [version],
    newer_maintained_version: null,
    configurations,
  };
}

const ADAPTERS: Adapter[] = [
  adapter("netbox", "1.4.0", { kind: "image" }, 40),
  adapter("peeringmanager", "2.3.0", { kind: "file" }, 7),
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
  source("opsmill-infrahub-sync", OPSMILL, false),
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
    reserved_name_override: false,
    ...overrides,
  };
}

function job(id: string, state: BuildJob["state"], overrides: Partial<BuildJob> = {}): BuildJob {
  return {
    build_job_id: id,
    state,
    cause: null,
    message: null,
    adapter: state === "waiting" ? null : { name: "acme-racktables", version: "2.1.0" },
    source: {
      kind: "adapter-source",
      adapter_source: "acme-adapters",
      address: ACME,
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
    },
    check: false,
    requested_by: "alice",
    requested_at: AT,
    started_at: state === "waiting" ? null : "2026-12-01T10:00:05Z",
    ended_at: state === "built" || state === "failed" ? "2026-12-01T10:01:00Z" : null,
    install: null,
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

/** Answers of a mocked Sync API: the reads, the build jobs as queues of states, and each POST in turn. */
function mockApi({
  administrator = true,
  permissions = administrator
    ? ["read-adapters", "manage-adapters", "read-adapter-builds", "manage-adapter-sources"]
    : ["read-adapters", "read-adapter-builds"],
  sourceBuilds = true,
  prebuiltInstalls = true,
  adapters = ADAPTERS,
  sources = SOURCES,
  sourcesFail = false,
}: {
  administrator?: boolean;
  permissions?: string[];
  sourceBuilds?: boolean;
  prebuiltInstalls?: boolean;
  adapters?: Adapter[];
  sources?: AdapterSource[];
  sourcesFail?: boolean;
} = {}) {
  const builds = new Map<string, BuildJob[]>();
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
  vi.spyOn(fetchClient, "GET").mockImplementation((async (path: string, init?: Init) => {
    gets.push(path);
    if (path === "/me")
      return answerOf({
        status: 200,
        body: {
          name: "alice",
          administrator,
          permissions,
          source_builds: sourceBuilds,
          prebuilt_installs: prebuiltInstalls,
        },
      });
    if (path === "/adapters")
      return answerOf({ status: 200, body: { items: adapters, next_cursor: null } });
    if (path === "/adapter-sources")
      return sourcesFail
        ? answerOf({ status: 500, body: envelope("internal-error", 500, "the store failed") })
        : answerOf({ status: 200, body: { items: saved } });
    if (path === "/adapter-builds/{build_job_id}") {
      const queue = builds.get(init?.params.path.build_job_id ?? "") ?? [];
      const next = queue.length > 1 ? queue.shift() : queue[0];
      return next
        ? answerOf({ status: 200, body: next })
        : answerOf({ status: 404, body: envelope("adapter-build-not-found", 404, "no build job") });
    }
    throw new Error(`unexpected GET ${path}`);
  }) as never);
  vi.spyOn(fetchClient, "POST").mockImplementation((async (path: string, init: Init) => {
    posts.push({ path, init });
    const next = replies.shift();
    if (!next) throw new Error(`unexpected POST ${path}`);
    if (path === "/adapter-sources" && next.status === 201) saved.push(next.body as AdapterSource);
    return answerOf(next);
  }) as never);
  return { builds, replies, posts, gets };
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

/** Lets the page poll a build job: 2 seconds pass. */
async function tick() {
  await act(() => vi.advanceTimersByTimeAsync(2_100));
}

function drop(zip: Uint8Array, name: string) {
  const file = new File([zip.slice()], name, { type: "application/zip" });
  fireEvent.change(screen.getByTestId("zip-input"), { target: { files: [file] } });
}

const declaration = (name: string, version: string) =>
  JSON.stringify({ format_version: 1, name, version });

const prebuilt = (name: string, version: string) =>
  buildZip([
    { name: "infrahub-sync-adapter.json", data: declaration(name, version), deflate: true },
    { name: `${name}_adapter-${version}.dist-info/RECORD`, data: "" },
    { name: `${name}_adapter/__init__.py`, data: "" },
  ]);

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("AdaptersPage, install from an adapter source", () => {
  it("checks, then installs, and follows each build job until it is built", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    type("Directory", "adapters/racktables");
    api.replies.push({ status: 202, body: job("job-1", "waiting", { check: true }) });
    api.builds.set("job-1", [
      job("job-1", "waiting", { check: true }),
      job("job-1", "built", {
        check: true,
        install: answer("acme-racktables", "2.1.0", {
          check: true,
          history_id: null,
          libraries_checked: false,
        }),
      }),
    ]);
    press("Check");

    await waitFor(() => expect(search().build).toBe("job-1"));
    const [check] = api.posts;
    expect(check.path).toBe("/adapters/install/adapter-source");
    expect(check.init.body).toEqual({
      adapter_source: "acme-adapters",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: CHECK_REASON,
      check: true,
    });
    expect(screen.getByText("Waiting for a worker")).toBeTruthy();

    await tick();
    await tick();
    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");

    type("Reason", "Racktables 2.1 fixes the rack units");
    api.replies.push({ status: 202, body: job("job-2", "waiting") });
    api.builds.set("job-2", [
      job("job-2", "waiting"),
      job("job-2", "building"),
      job("job-2", "built", { install: answer("acme-racktables", "2.1.0") }),
    ]);
    press("Install acme-racktables 2.1.0");

    await waitFor(() => expect(search().build).toBe("job-2"));
    const install = api.posts[1];
    expect(install.init.body).toEqual({
      adapter_source: "acme-adapters",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: "Racktables 2.1 fixes the rack units",
      check: false,
    });
    expect(keyOf(install)).not.toBe(keyOf(check));

    await tick();
    await tick();
    await tick();
    await screen.findByText("acme-racktables 2.1.0 is active");
    press("Done");
    await waitFor(() => expect(search().build).toBeUndefined());
  });

  it("asks for the reason before an install without a check", async () => {
    const api = mockApi();
    await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    press("Install without a check");

    expect(screen.getByText("Type the reason for this install.")).toBeTruthy();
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

    api.replies.push({ status: 201, body: source("opsmill-infrahub-sync", OPSMILL, false) });
    press("Add the OpsMill repository");

    await waitFor(() => expect(search().source).toBe("opsmill-infrahub-sync"));
    expect(api.posts[0].init.body).toEqual({
      name: "opsmill-infrahub-sync",
      address: OPSMILL,
      token: null,
    });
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
    api.replies.push({ status: 202, body: job("job-u", "waiting", { check: true }) });
    api.builds.set("job-u", [job("job-u", "waiting", { check: true })]);
    press("Check");

    await waitFor(() => expect(search().build).toBe("job-u"));
    expect(api.posts[0].init.body).toMatchObject({
      adapter_source: "acme-adapters",
      reference: "servicenow-cmdb/v0.15.0",
      directory: "adapters/servicenow",
    });
  });

  it("updates an adapter of the image from the OpsMill repository at adapters/<name>/", async () => {
    mockApi();
    await show("/adapters?entry=image");

    press("Update netbox");
    expect((screen.getByLabelText("From opsmill-infrahub-sync") as HTMLInputElement).checked).toBe(
      true
    );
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

describe("AdaptersPage, a .zip", () => {
  it("refuses a .zip that is neither kind before any request", async () => {
    const api = mockApi();
    await show("/adapters?entry=files");

    drop(buildZip([{ name: "README.md", data: "hello" }]), "notes.zip");

    await screen.findByText(/notes\.zip: This \.zip holds no infrahub-sync-adapter\.json/);
    expect(api.posts).toHaveLength(0);
  });

  it("refuses a prebuilt file under a reserved name, then accepts it with the option and a new key", async () => {
    const api = mockApi();
    await show("/adapters?entry=files");

    api.replies.push({
      status: 422,
      body: envelope("adapter-name-reserved", 422, "the adapter name 'netbox' is reserved", {
        name: "netbox",
      }),
    });
    drop(prebuilt("netbox", "1.5.0"), "netbox-1.5.0.zip");

    const option = await screen.findByLabelText(
      /Install netbox from this file under its reserved name/
    );
    expect(screen.getByText("This adapter name is reserved")).toBeTruthy();
    const [first] = api.posts;
    expect(first.path).toBe("/adapters/install/file");
    expect(first.init.params.query).toEqual({ reason: CHECK_REASON, check: true });
    expect(first.init.headers).toEqual({ "Content-Type": "application/zip" });
    const sentBytes = first.init.bodySerializer(first.init.body) as Uint8Array;
    expect(sentBytes).toEqual(prebuilt("netbox", "1.5.0"));

    api.replies.push({
      status: 200,
      body: answer("netbox", "1.5.0", {
        check: true,
        history_id: null,
        previous_version: "1.4.0",
        reserved_name_override: true,
      }),
    });
    fireEvent.click(option);
    await screen.findByText("Check passed: netbox 1.5.0 can be installed");
    const second = api.posts[1];
    expect(second.init.params.query).toEqual({
      reason: CHECK_REASON,
      check: true,
      allow_reserved_name: true,
    });
    expect(keyOf(second)).not.toBe(keyOf(first));

    type("Reason", "Release file of netbox 1.5.0 for the offline site");
    api.replies.push({
      status: 201,
      body: answer("netbox", "1.5.0", { previous_version: "1.4.0", reserved_name_override: true }),
    });
    press("Install netbox 1.5.0");

    await screen.findByText("netbox 1.5.0 is active");
    const third = api.posts[2];
    expect(third.init.params.query).toEqual({
      reason: "Release file of netbox 1.5.0 for the offline site",
      check: false,
      allow_reserved_name: true,
    });
    expect(new Set([first, second, third].map(keyOf)).size).toBe(3);
    expect(
      screen.getByText("Installed under the reserved name netbox. The history records it.")
    ).toBeTruthy();
  });

  it("never offers the option for infrahub", async () => {
    const api = mockApi();
    await show("/adapters?entry=files");

    api.replies.push({
      status: 422,
      body: envelope("adapter-name-reserved", 422, "the adapter name 'infrahub' is reserved", {
        name: "infrahub",
      }),
    });
    drop(prebuilt("infrahub", "1.0.0"), "infrahub.zip");

    await screen.findByText("This adapter name is reserved");
    expect(screen.queryByLabelText(/under its reserved name/)).toBeNull();
    expect(api.posts).toHaveLength(1);
  });

  it("does not say that the history records a reserved name when the version was already active", () => {
    render(
      <AnswerSummary
        answer={answer("netbox", "1.5.0", {
          history_id: null,
          previous_version: "1.5.0",
          reserved_name_override: true,
        })}
      />
    );

    expect(screen.getByText("netbox 1.5.0 was already active")).toBeTruthy();
    expect(screen.getByText("Nothing changed.")).toBeTruthy();
    expect(screen.queryByText(/under the reserved name/)).toBeNull();
  });

  it("says that a version is known with another checksum (409 adapter-version-exists)", async () => {
    mockApi().replies.push({
      status: 409,
      body: envelope(
        "adapter-version-exists",
        409,
        "peeringmanager 2.3.0 is known with another checksum"
      ),
    });
    await show("/adapters?entry=files");

    drop(prebuilt("peeringmanager", "2.3.0"), "peeringmanager-2.3.0.zip");

    await screen.findByText("peeringmanager 2.3.0 is already known with another checksum");
    expect(screen.getByText(/adapter-version-exists · HTTP 409/)).toBeTruthy();
  });

  it("sends a source archive to the source route, and follows its build job", async () => {
    const api = mockApi();
    await show("/adapters?entry=files");

    api.replies.push({
      status: 200,
      body: answer("acme-racktables", "2.1.0", {
        check: true,
        history_id: null,
        libraries_checked: false,
      }),
    });
    drop(
      buildZip([
        { name: "infrahub-sync-adapter.json", data: declaration("acme-racktables", "2.1.0") },
        { name: "pyproject.toml", data: "[project]" },
        { name: "uv.lock", data: "version = 1" },
      ]),
      "racktables.zip"
    );

    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    expect(api.posts[0].path).toBe("/adapters/install/source");
    expect(
      screen.getByText(/The libraries are checked when a worker builds the file/)
    ).toBeTruthy();

    type("Reason", "Racktables from its source");
    const archiveJob = job("job-a", "waiting", {
      source: { kind: "archive", sha256: "d".repeat(64) },
    });
    api.replies.push({ status: 202, body: archiveJob });
    api.builds.set("job-a", [archiveJob]);
    press("Install acme-racktables 2.1.0");

    await waitFor(() => expect(search().build).toBe("job-a"));
    expect(api.posts[1].init.params.query).toEqual({
      reason: "Racktables from its source",
      check: false,
    });
    expect(await screen.findByText("Waiting for a worker")).toBeTruthy();
  });
});

describe("AdaptersPage, build jobs", () => {
  it("shows the install refusal after a successful build", async () => {
    const api = mockApi();
    api.builds.set("job-r", [
      job("job-r", "built", {
        install: envelope(
          "adapter-version-exists",
          409,
          "This version exists with another checksum."
        ),
      }),
    ]);
    await show("/adapters?build=job-r");

    const alert = await screen.findByRole("alert");
    expect(
      within(alert).getByText("acme-racktables 2.1.0 is already known with another checksum")
    ).toBeTruthy();
  });

  it("shows a failed build with its cause, and offers to change the tag", async () => {
    const api = mockApi();
    api.builds.set("job-f", [
      job("job-f", "failed", {
        cause: "adapter-source-lock-missing",
        message: "The project holds no uv.lock. Run uv lock in the project and commit the lock.",
      }),
    ]);
    await show("/adapters?source=acme-adapters&build=job-f");

    await screen.findByText("The worker could not build the adapter");
    expect(screen.getByText(/The project holds no uv.lock/)).toBeTruthy();
    expect(screen.getByText("adapter-source-lock-missing")).toBeTruthy();

    press("Change the tag");
    await waitFor(() => expect(search().build).toBeUndefined());
    expect((screen.getByLabelText("Tag or commit") as HTMLInputElement).value).toBe(
      "racktables/v2.1.0"
    );
  });

  it("shows the stage a build job failed in, and the later stages as not started", async () => {
    const api = mockApi();
    api.builds.set("job-b", [job("job-b", "failed", { cause: "adapter-build-failed" })]);
    api.builds.set("job-w", [
      job("job-w", "failed", { started_at: null, adapter: null, cause: "adapter-build-not-taken" }),
    ]);
    await show("/adapters?build=job-b");

    // Failed while building: the wait is done, the build failed and the install never started.
    let stages = within(await screen.findByRole("list", { name: "Build job" }));
    expect(stages.getByText("Waiting for a worker")).toBeTruthy();
    expect(stages.getByText("Build failed")).toBeTruthy();
    expect(stages.queryByText("Building")).toBeNull();
    expect(stages.getAllByText("not started")).toHaveLength(1);

    cleanup();
    await show("/adapters?build=job-w");

    // No worker took the job: it failed while waiting, so nothing was built.
    stages = within(await screen.findByRole("list", { name: "Build job" }));
    expect(stages.getByText("Build failed")).toBeTruthy();
    expect(stages.queryByText("Waiting for a worker")).toBeNull();
    expect(stages.getByText("Building")).toBeTruthy();
    expect(stages.getAllByText("not started")).toHaveLength(2);
  });

  it("shows the times the Sync API records, and the end of the job for the install stage", async () => {
    const api = mockApi();
    api.builds.set("job-t", [job("job-t", "built")]);
    await show("/adapters?build=job-t");

    // The job records its request, the start of its build and its end; the install has no start of
    // its own, so the install stage shows when the job ended, never the start of the build again.
    const time = (iso: string) => new Date(iso).toLocaleTimeString("en-GB");
    const stages = within(await screen.findByRole("list", { name: "Build job" }));
    expect(stages.getByText(`started ${time(AT)}`)).toBeTruthy();
    expect(stages.getAllByText(`started ${time("2026-12-01T10:00:05Z")}`)).toHaveLength(1);
    expect(stages.getByText(`ended ${time("2026-12-01T10:01:00Z")}`)).toBeTruthy();
  });

  it("lets a build job that cannot be read be closed", async () => {
    mockApi();
    await show("/adapters?build=unknown-job");

    await screen.findByText("No build job");
    press("Close");

    await waitFor(() => expect(search().build).toBeUndefined());
    expect(screen.queryByText("No build job")).toBeNull();
  });

  it("lists the configurations that are not valid with the new version", async () => {
    const api = mockApi();
    api.builds.set("job-n", [
      job("job-n", "built", {
        adapter: { name: "netbox", version: "1.5.0" },
        install: answer("netbox", "1.5.0", {
          previous_version: "1.4.0",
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
      }),
    ]);
    await show("/adapters?build=job-n");

    await screen.findByText("1 of 40 configurations are not valid with netbox 1.5.0");
    const link = screen.getByRole("link", { name: "netbox-lab" });
    expect(link.getAttribute("href")).toBe("/configs/cfg-1");
    expect(screen.getByText("version 3 (latest), used by nightly")).toBeTruthy();
    expect(screen.getByText("unknown-setting at /configuration/source/settings/x")).toBeTruthy();
  });

  it("keeps a build job across a change of side entry and a reload", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = mockApi();
    const view = await show("/adapters?source=acme-adapters");

    press("Install from acme-adapters");
    type("Tag or commit", "racktables/v2.1.0");
    api.replies.push({ status: 202, body: job("job-k", "waiting", { check: true }) });
    api.builds.set("job-k", [job("job-k", "waiting", { check: true })]);
    press("Check");
    await waitFor(() => expect(search().build).toBe("job-k"));

    fireEvent.click(side().getByRole("button", { name: /^Sync image/ }));
    await waitFor(() => expect(search().entry).toBe("image"));
    expect(search().build).toBe("job-k");
    expect(screen.getByText("Waiting for a worker")).toBeTruthy();

    fireEvent.click(side().getByRole("button", { name: /^acme-adapters/ }));
    await waitFor(() => expect(search().source).toBe("acme-adapters"));
    const href = router.state.location.href;
    view.unmount();

    api.builds.set("job-k", [
      job("job-k", "built", {
        check: true,
        install: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
      }),
    ]);
    await show(href);

    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    expect(screen.getByRole("list", { name: "Build job" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Install acme-racktables 2.1.0" })).toBeTruthy();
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

it("keeps repository installs available and removes ZIP controls in source-only mode", async () => {
  mockApi({ prebuiltInstalls: false });
  await show("/adapters?entry=files");
  expect(
    side()
      .getByRole("button", { name: /^All adapters/ })
      .getAttribute("aria-current")
  ).toBe("true");
  expect(side().queryByRole("button", { name: /Uploaded files/ })).toBeNull();
  press("Update netbox");
  expect(screen.queryByText("From a .zip file")).toBeNull();
  expect(screen.queryByText("Use the release file instead")).toBeNull();
  fireEvent.click(side().getByRole("button", { name: /^acme-adapters/ }));
  expect(await screen.findByRole("button", { name: "Install from acme-adapters" })).toBeTruthy();
});

describe("AdaptersPage, prebuilt-only mode", () => {
  it("shows a saved source check without offering installation", async () => {
    const api = mockApi({ sourceBuilds: false });
    api.builds.set("job-k", [
      job("job-k", "built", {
        check: true,
        install: answer("acme-racktables", "2.1.0", { check: true, history_id: null }),
      }),
    ]);
    await show("/adapters?source=acme-adapters&build=job-k");

    await screen.findByText("Check passed: acme-racktables 2.1.0 can be installed");
    expect(screen.queryByRole("button", { name: "Install acme-racktables 2.1.0" })).toBeNull();
  });

  it("shows a failed source build without offering to change the tag", async () => {
    const api = mockApi({ sourceBuilds: false });
    api.builds.set("job-f", [job("job-f", "failed", { cause: "adapter-source-lock-missing" })]);
    await show("/adapters?source=acme-adapters&build=job-f");

    await screen.findByText("adapter-source-lock-missing");
    expect(screen.queryByRole("button", { name: "Change the tag" })).toBeNull();
  });

  it("hides source installs and the add entry, and opens All adapters for entry=add", async () => {
    mockApi({ sourceBuilds: false });
    await show("/adapters?entry=add");

    expect(
      side()
        .getByRole("button", { name: /^All adapters/ })
        .getAttribute("aria-current")
    ).toBe("true");
    expect(side().queryByRole("button", { name: /Add a source/ })).toBeNull();
    expect(screen.queryByText("Add an adapter source")).toBeNull();
    fireEvent.click(side().getByRole("button", { name: /^acme-adapters/ }));
    await waitFor(() => expect(search().source).toBe("acme-adapters"));
    expect(screen.queryByRole("button", { name: /^Install from/ })).toBeNull();
  });

  it("refuses a dropped source archive before any request", async () => {
    const api = mockApi({ sourceBuilds: false });
    await show("/adapters?entry=files");

    drop(
      buildZip([
        { name: "infrahub-sync-adapter.json", data: declaration("acme-racktables", "2.1.0") },
        { name: "pyproject.toml", data: "[project]" },
        { name: "uv.lock", data: "version = 1" },
      ]),
      "racktables.zip"
    );

    expect(
      await screen.findByText("Building from source is turned off on this deployment.")
    ).toBeTruthy();
    expect(api.posts).toHaveLength(0);
  });

  it("checks and installs a prebuilt file", async () => {
    const api = mockApi({ sourceBuilds: false });
    await show("/adapters?entry=files");
    api.replies.push({ status: 200, body: answer("peeringmanager", "2.4.0", { check: true }) });
    drop(prebuilt("peeringmanager", "2.4.0"), "peeringmanager-2.4.0.zip");

    await screen.findByText("Check passed: peeringmanager 2.4.0 can be installed");
    expect(api.posts[0].path).toBe("/adapters/install/file");
    type("Reason", "prebuilt release");
    api.replies.push({ status: 200, body: answer("peeringmanager", "2.4.0") });
    press("Install peeringmanager 2.4.0");
    await screen.findByText("peeringmanager 2.4.0 is active");
    expect(api.posts[1].path).toBe("/adapters/install/file");
  });

  it.each([
    "netbox",
    "servicenow",
    "peeringmanager",
  ])("offers only the file drop area when updating %s", async (name) => {
    mockApi({ sourceBuilds: false });
    await show("/adapters");

    press(`Update ${name}`);
    expect(screen.queryByRole("radiogroup", { name: "Update from" })).toBeNull();
    expect(screen.getByText(/Drop the .*here, or/)).toBeTruthy();
    expect(screen.queryByText(/Add the OpsMill repository/)).toBeNull();
  });
});

describe("AdaptersPage, another account", () => {
  it("views the list and the sources of the active versions, with no control", async () => {
    // An account without build reads, as on a Sync API that grants them to fewer accounts.
    const api = mockApi({ administrator: false, permissions: ["read-adapters"] });
    await show("/adapters?build=restricted", { administrator: false });
    expect(api.gets).not.toContain("/adapter-builds/{build_job_id}");

    expect(screen.getByText("Ask an Adapter Manager to install an adapter version.")).toBeTruthy();
    expect(side().getByRole("button", { name: /^acme-adapters/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Update/ })).toBeNull();
    expect(side().queryByRole("button", { name: /Add a source/ })).toBeNull();

    fireEvent.click(side().getByRole("button", { name: /^acme-adapters/ }));
    await waitFor(() => expect(search().source).toBe("acme-adapters"));
    expect(screen.queryByRole("button", { name: /^Install from/ })).toBeNull();

    fireEvent.click(side().getByRole("button", { name: /^Uploaded files/ }));
    await waitFor(() => expect(search().entry).toBe("files"));
    expect(screen.queryByTestId("zip-input")).toBeNull();
    expect(api.gets).not.toContain("/adapter-sources");
  });
});

it("lets an Adapter Manager update installed software without offering source administration", async () => {
  const api = mockApi({
    administrator: false,
    permissions: ["read-adapters", "manage-adapters", "read-adapter-builds"],
  });
  await show("/adapters?entry=add", { administrator: false });
  fireEvent.click(await screen.findByRole("button", { name: "Update netbox" }));
  expect(screen.queryByRole("button", { name: "Add the OpsMill repository" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Add a source" })).toBeNull();
  press("Install from a saved source");
  expect(await screen.findByLabelText("Adapter source name")).toBeTruthy();
  expect(api.gets).not.toContain("/adapter-sources");
});
