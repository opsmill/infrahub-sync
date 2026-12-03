import { useSyncExternalStore } from "react";

const STORAGE_KEY = "infrahub-sync.session-token";

/** The token to keep for a typed value: trimmed, or `undefined` when nothing is left. */
export function normalizeToken(value: string | null | undefined): string | undefined {
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

/** The `Authorization` header value that carries a token. */
export function bearer(token: string): string {
  return `Bearer ${token}`;
}

/**
 * True when a 401 answers a request that carried the token held now, for example after the session
 * ended. A 401 for a request sent with an earlier token must not remove a token kept since.
 */
export function refusesHeldToken(
  status: number,
  sentAuthorization: string | null,
  held: string | undefined
): boolean {
  return status === 401 && held !== undefined && sentAuthorization === bearer(held);
}

const listeners = new Set<() => void>();
const clearedListeners = new Set<() => void>();

/** Move an existing tab session into shared storage on the first visit after an upgrade. */
function initialToken(): string | undefined {
  if (typeof window === "undefined") return undefined;
  let legacy: string | undefined;
  try {
    legacy = normalizeToken(sessionStorage.getItem(STORAGE_KEY));
    if (legacy) sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Shared storage may still be available.
  }
  try {
    const shared = localStorage.getItem(STORAGE_KEY);
    if (shared === null && legacy) localStorage.setItem(STORAGE_KEY, legacy);
    return shared === null ? legacy : normalizeToken(shared);
  } catch {
    return legacy;
  }
}

let token = initialToken();
let sessionVersion = 0;

function update(next: string | undefined) {
  if (next === token) return;
  const previous = token;
  token = next;
  sessionVersion++;
  if (previous) for (const listener of clearedListeners) listener();
  for (const listener of listeners) listener();
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key !== STORAGE_KEY && event.key !== null) return;
    if (event.storageArea === localStorage) {
      // The value may already have changed again since the event was queued.
      update(normalizeToken(localStorage.getItem(STORAGE_KEY)));
    }
  });
}

/** The session used by requests from this page. */
export function getToken(): string | undefined {
  return token;
}

/** Share a successful sign-in with other windows at the same origin. */
export function setToken(value: string) {
  const next = normalizeToken(value);
  if (!next) return;
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // The token still applies to this page until a reload.
  }
  update(next);
}

/** End the specified session, preserving a newer sign-in from another tab. */
export function clearToken(expected: string | undefined) {
  if (!expected || expected !== token) return;
  try {
    const current = normalizeToken(localStorage.getItem(STORAGE_KEY));
    if (current && current !== expected) {
      update(current);
      return;
    }
    // An empty value prevents an older tab-only session from being migrated after sign-out.
    localStorage.setItem(STORAGE_KEY, "");
  } catch {
    // Storage is unavailable. Clear the in-memory session below.
  }
  update(undefined);
}

/** Calls the listener when a session ends or is replaced, so its cached data can be discarded. */
export function onTokenCleared(listener: () => void): () => void {
  clearedListeners.add(listener);
  return () => clearedListeners.delete(listener);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The current session, including sign-in and sign-out in another window. */
export function useToken(): string | undefined {
  return useSyncExternalStore(subscribe, getToken);
}

/** A non-secret React key to remount account-specific UI whenever the session changes. */
export function useSessionKey(): number | undefined {
  return useSyncExternalStore(subscribe, () => (token ? sessionVersion : undefined));
}
