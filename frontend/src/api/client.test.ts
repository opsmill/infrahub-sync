// @vitest-environment jsdom
import { QueryObserver } from "@tanstack/react-query";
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

import { fetchClient, queryClient } from "./client";
import { meQuery } from "./queries";
import { clearToken, getToken, setToken } from "./token";

const refusal = () =>
  Response.json(
    { error: { status: 403, code: "forbidden", message: "permission required" } },
    { status: 403 }
  );

/** Answers `/me` and refuses every write; returns the paths requested. */
function stubApi() {
  const paths: string[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const path = new URL(request.url).pathname.replace(/^\/api/, "");
    paths.push(path);
    if (request.method === "POST") return refusal();
    return Response.json({ actor: "alice", administrator: false, permissions: [] });
  });
  return paths;
}

/** Keeps the `/me` query active, as a page that shows the account does. */
async function watchMe() {
  const observer = new QueryObserver(queryClient, meQuery());
  const stop = observer.subscribe(() => {});
  await vi.waitFor(() => expect(observer.getCurrentResult().isSuccess).toBe(true));
  return stop;
}

afterEach(() => {
  clearToken(getToken());
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("refetches the active /me query when the held token gets a permission refusal", async () => {
  const paths = stubApi();
  setToken("held");
  const stop = await watchMe();
  const result = await fetchClient.POST("/configs/validate", { body: { document: "{}" } });
  expect(result.response.status).toBe(403);
  await vi.waitFor(() => expect(paths.filter((path) => path === "/me")).toHaveLength(2));
  expect(getToken()).toBe("held");
  stop();
});

it("leaves /me alone when the refusal answers a token that is no longer held", async () => {
  const paths = stubApi();
  setToken("held");
  const stop = await watchMe();
  const result = await fetchClient.POST("/configs/validate", {
    body: { document: "{}" },
    headers: { Authorization: "Bearer earlier" },
  });
  expect(result.response.status).toBe(403);
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(paths.filter((path) => path === "/me")).toHaveLength(1);
  stop();
});
