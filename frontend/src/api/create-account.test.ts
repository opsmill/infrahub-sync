// @vitest-environment jsdom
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

import { createAccount } from "./actions";

afterEach(() => vi.unstubAllGlobals());

/** Answers `POST /accounts` with a created account; returns the bodies that were sent. */
function stubApi() {
  const bodies: unknown[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    bodies.push(await request.json());
    return Response.json(
      {
        name: "carol",
        roles: [],
        handoff_required_for: [],
        administrator: false,
        disabled: false,
        environment_managed: false,
        created_at: "2026-12-01T10:00:00Z",
      },
      { status: 201 }
    );
  });
  return bodies;
}

it("sends the chosen roles with the creation of the account", async () => {
  const bodies = stubApi();
  await createAccount("carol", "a long password", false, ["adapter-manager"], "");
  expect(bodies).toEqual([
    {
      name: "carol",
      password: "a long password",
      administrator: false,
      roles: ["adapter-manager"],
      reason: null,
    },
  ]);
});

it("leaves the roles out of the request when none is chosen", async () => {
  const bodies = stubApi();
  await createAccount("carol", "a long password", false, [], "");
  expect(bodies).toEqual([
    { name: "carol", password: "a long password", administrator: false, reason: null },
  ]);
});
