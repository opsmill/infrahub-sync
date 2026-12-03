import { QueryClient } from "@tanstack/react-query";
import createFetchClient from "openapi-fetch";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installAdapterZip, installFromAdapterSource } from "./actions";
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
  path: "/adapters/install/file" | "/adapters/install/source" | "/adapters/install/adapter-source"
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
  const bytes = new Uint8Array([0x50, 0x4b, 0x05, 0x06, 1, 2, 3, 4, 5]);

  it("sends the bytes of a prebuilt file as application/zip, with the query and the key", async () => {
    const request = await sentRequest(
      () =>
        installAdapterZip(
          "file",
          bytes,
          { reason: "Offline site", check: false, allowReservedName: true },
          "key-1"
        ),
      "/adapters/install/file"
    );

    const url = new URL(request.url);
    expect(url.pathname).toBe("/api/adapters/install/file");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      reason: "Offline site",
      check: "false",
      allow_reserved_name: "true",
    });
    expect(request.headers.get("Content-Type")).toBe("application/zip");
    expect(request.headers.get("Idempotency-Key")).toBe("key-1");
    expect(new Uint8Array(await request.arrayBuffer())).toEqual(bytes);
  });

  it("sends a source archive without the option of a reserved name", async () => {
    const request = await sentRequest(
      () => installAdapterZip("archive", bytes, { reason: "r", check: true }, "key-2"),
      "/adapters/install/source"
    );

    expect(Object.fromEntries(new URL(request.url).searchParams)).toEqual({
      reason: "r",
      check: "true",
    });
    expect(request.headers.get("Content-Type")).toBe("application/zip");
    expect((await request.arrayBuffer()).byteLength).toBe(bytes.length);
  });

  it("sends the install from an adapter source as JSON, without an empty directory", async () => {
    const request = await sentRequest(
      () =>
        installFromAdapterSource(
          {
            adapterSource: "acme",
            reference: " racktables/v2.1.0 ",
            directory: "  ",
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
      reason: "Fix",
      check: false,
    });
  });
});
