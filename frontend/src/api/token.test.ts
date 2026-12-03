// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const key = "infrahub-sync.session-token";

describe("shared browser session", () => {
  beforeEach(() => {
    vi.resetModules();
    // Give each simulated page its own storage event listeners.
    vi.stubGlobal("window", new EventTarget());
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("migrates a tab-only sign-in and lets a newly opened page reuse it", async () => {
    sessionStorage.setItem(key, "old-session");
    const page = await import("./token");
    expect(page.getToken()).toBe("old-session");
    expect(sessionStorage.getItem(key)).toBeNull();

    vi.resetModules();
    const newPage = await import("./token");
    expect(newPage.getToken()).toBe("old-session");
  });

  it("discards the previous account's data when another window switches accounts or signs out", async () => {
    const page = await import("./token");
    page.setToken("first");
    const discard = vi.fn();
    page.onTokenCleared(discard);

    localStorage.setItem(key, "second");
    window.dispatchEvent(new StorageEvent("storage", { key, storageArea: localStorage }));
    expect(page.getToken()).toBe("second");
    expect(discard).toHaveBeenCalledTimes(1);

    localStorage.clear();
    window.dispatchEvent(new StorageEvent("storage", { key: null, storageArea: localStorage }));
    expect(page.getToken()).toBeUndefined();
    expect(discard).toHaveBeenCalledTimes(2);
  });

  it("preserves a newer sign-in when an older request finishes before the storage event", async () => {
    const page = await import("./token");
    page.setToken("first");
    localStorage.setItem(key, "second");
    page.clearToken("first");
    expect(page.getToken()).toBe("second");
    expect(localStorage.getItem(key)).toBe("second");
  });

  it("keeps an old tab from restoring its private session after sign-out", async () => {
    const page = await import("./token");
    page.setToken("shared-session");
    page.clearToken("shared-session");
    sessionStorage.setItem(key, "older-tab-session");
    vi.resetModules();
    expect((await import("./token")).getToken()).toBeUndefined();
    expect(sessionStorage.getItem(key)).toBeNull();
  });

  it("can sign in and out in memory when the browser blocks storage", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Storage blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Storage blocked", "SecurityError");
    });
    const page = await import("./token");
    page.setToken("page-session");
    expect(page.getToken()).toBe("page-session");
    page.clearToken("page-session");
    expect(page.getToken()).toBeUndefined();
  });
});
