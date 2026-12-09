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
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { fetchClient } from "#/api/client";
import { CredentialsPage } from "./CredentialsPage";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each([
  { role: "Configuration Manager", permissions: ["read-credentials"], canCreate: false },
  {
    role: "Credential Manager",
    permissions: ["read-credentials", "manage-credentials"],
    canCreate: true,
  },
])("opens a linked credential form only with the required permission ($role)", async ({
  permissions,
  canCreate,
}) => {
  Element.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = vi.fn();
      disconnect = vi.fn();
      unobserve = vi.fn();
    }
  );
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.spyOn(fetchClient, "GET").mockImplementation((async (path: string) => {
    const data =
      path === "/me"
        ? { administrator: false, permissions }
        : {
            items: [
              {
                name: "existing",
                description: "",
                fields: ["token"],
                revision: 1,
                created_at: "2026-01-01T00:00:00Z",
                created_by: "alice",
                updated_at: "2026-01-01T00:00:00Z",
                updated_by: "alice",
              },
            ],
            next_offset: null,
          };
    return { data, response: new Response(null, { status: 200 }) };
  }) as never);
  const root = createRootRoute({ component: Outlet });
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/credentials",
        validateSearch: (search) => ({ new: search.new }),
        component: CredentialsPage,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: ["/credentials?new=example"] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  );
  await screen.findByText("existing");
  expect(Boolean(screen.queryByDisplayValue("example"))).toBe(canCreate);
  expect(Boolean(screen.queryByRole("button", { name: "New credential" }))).toBe(canCreate);
});
