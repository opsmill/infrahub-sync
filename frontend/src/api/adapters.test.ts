import { QueryClient } from "@tanstack/react-query";
import createFetchClient from "openapi-fetch";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFromAdapterSource } from "./actions";
import { fetchClient } from "./client";
import { adaptersQuery } from "./queries";
import type { Adapter } from "./types";
import type { paths } from "./types.generated";

afterEach(() => {
  vi.restoreAllMocks();
});

const item = (name: string) => ({ name }) as Adapter;

describe("adaptersQuery", () => {
  it("reads every page of the cursor", async () => {
    const get = vi.spyOn(fetchClient, "GET").mockImplementation((async (
      _path: string,
      init: { params: { query: { cursor?: string } } }
    ) => {
      const cursor = init.params.query.cursor;
      const body = cursor
        ? { items: [item("netbox")], next_cursor: null }
        : { items: [item("aci")], next_cursor: "page-2" };
      return { data: body, response: new Response(null, { status: 200 }) };
    }) as never);

    const items = await new QueryClient().fetchQuery(adaptersQuery());

    expect(items.map((a) => a.name)).toEqual(["aci", "netbox"]);
    expect(get.mock.calls.map((call) => (call[1] as { params: unknown }).params)).toEqual([
      { query: { limit: 200 } },
      { query: { limit: 200, cursor: "page-2" } },
    ]);
  });
});

/**
 * Replays the options that the page gave the fetch client through a client with an absolute
 * address and a stub `fetch`, so the test reads the request that openapi-fetch sends.
 */
async function sentRequest(
  send: () => Promise<unknown>,
  path: "/adapters/install/adapter-source"
): Promise<Request> {
  const post = vi.spyOn(fetchClient, "POST").mockResolvedValue({
    data: {},
    response: new Response(null, { status: 200 }),
  } as never);
  await send();
  const init = post.mock.calls[0][1];
  let request: Request | undefined;
  const client = createFetchClient<paths>({
    baseUrl: "http://sync.test/api",
    fetch: async (r: Request) => {
      request = r;
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.POST(path, init as never);
  if (!request) throw new Error("no request");
  return request;
}

describe("the install requests on the wire", () => {
  it("sends the install from an adapter source as JSON, with the required directory trimmed", async () => {
    const request = await sentRequest(
      () =>
        installFromAdapterSource(
          {
            adapterSource: "acme",
            reference: " racktables/v2.1.0 ",
            directory: " adapters/racktables ",
            reason: "Fix",
            check: false,
          },
          "key-3"
        ),
      "/adapters/install/adapter-source"
    );

    expect(request.headers.get("Content-Type")).toBe("application/json");
    expect(request.headers.get("Idempotency-Key")).toBe("key-3");
    expect(await request.json()).toEqual({
      adapter_source: "acme",
      reference: "racktables/v2.1.0",
      directory: "adapters/racktables",
      reason: "Fix",
      check: false,
    });
  });
});
