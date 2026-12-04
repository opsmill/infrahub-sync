import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { $api, fetchClient } from "./client";
import { scheduleQuery } from "./queries";
import type { AdapterAnswer, BuildJob, Schedule } from "./types";

/**
 * One idempotency key per intent. A dialog keeps its key while it is open, so pressing the
 * button again after a lost response retries the same request instead of creating a second
 * run. `renew` starts a new intent.
 */
export function useIdempotencyKey(): [string, () => void] {
  const [key, setKey] = useState(() => crypto.randomUUID());
  return [key, () => setKey(crypto.randomUUID())];
}

/**
 * After any write, every list and the run itself are read again, whatever the answer: a refusal
 * such as `account-not-found` or a conflict means the lists on the page are out of date too.
 */
function useInvalidate() {
  const client = useQueryClient();
  return () => client.invalidateQueries();
}

export function useCreateRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs", { onSettled: invalidate });
}

export function useVerifyRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs/{run_id}/verify", { onSettled: invalidate });
}

export function useApproveRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs/{run_id}/approve", { onSettled: invalidate });
}

export function useApplyRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs/{run_id}/apply", { onSettled: invalidate });
}

export function useResumeRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs/{run_id}/resume", { onSettled: invalidate });
}

export function useCancelRun() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/runs/{run_id}/cancel", { onSettled: invalidate });
}

/* ---------- schedules ---------- */

/**
 * After a success, the returned schedule is written into the cache of its page before the
 * invalidation reads it again, so the page shows the state the action produced even when a poll
 * that started before the action answers later.
 */
function useStoreSchedule() {
  const client = useQueryClient();
  return (schedule: Schedule) =>
    client.setQueryData(scheduleQuery(schedule.schedule_id).queryKey, schedule);
}

export function useCreateSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules", { onSuccess: store, onSettled: invalidate });
}

export function useChangeSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules/{schedule_id}/change", {
    onSuccess: store,
    onSettled: invalidate,
  });
}

export function usePauseSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules/{schedule_id}/pause", {
    onSuccess: store,
    onSettled: invalidate,
  });
}

export function useResumeSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules/{schedule_id}/resume", {
    onSuccess: store,
    onSettled: invalidate,
  });
}

export function useDeleteSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules/{schedule_id}/delete", {
    onSuccess: store,
    onSettled: invalidate,
  });
}

export function useTakeOverSchedule() {
  const invalidate = useInvalidate();
  const store = useStoreSchedule();
  return $api.useMutation("post", "/schedules/{schedule_id}/take-over", {
    onSuccess: store,
    onSettled: invalidate,
  });
}

/* ---------- accounts and tokens ---------- */

/** After a change to an account or a token, the lists of accounts and tokens are read again. */
export function useInvalidateAccounts() {
  return useInvalidate();
}

export function useUpdateAccount() {
  const invalidate = useInvalidate();
  return $api.useMutation("patch", "/accounts/{name}", { onSettled: invalidate });
}

export function useChangeRole() {
  const invalidate = useInvalidateAccounts();
  return $api.useMutation("post", "/accounts/{name}/role-changes", { onSettled: invalidate });
}

export function useDecideRoleRequest() {
  const invalidate = useInvalidateAccounts();
  return $api.useMutation("post", "/role-requests/{request_id}/decision", {
    onSettled: invalidate,
  });
}

export function useUnlockAccount() {
  const invalidate = useInvalidate();
  return $api.useMutation("post", "/accounts/{name}/unlock", { onSettled: invalidate });
}

export function useDeleteAccount() {
  const invalidate = useInvalidate();
  return $api.useMutation("delete", "/accounts/{name}", { onSettled: invalidate });
}

export function useDeleteMyToken() {
  const invalidate = useInvalidate();
  return $api.useMutation("delete", "/me/tokens/{token_id}", { onSettled: invalidate });
}

export function useDeleteAccountToken() {
  const invalidate = useInvalidate();
  return $api.useMutation("delete", "/accounts/{name}/tokens/{token_id}", {
    onSettled: invalidate,
  });
}

/*
 * The requests below carry a password or answer with a token value. They call the fetch
 * client directly instead of `useMutation`, because a mutation keeps its body and its answer in
 * the query client, where the developer tools display them. The caller keeps nothing after the
 * answer, and invalidates the lists with `useInvalidateAccounts` after any answer.
 */

/** The answer to a request that carries a secret: its data, or the error to describe. */
export type SecretResult<T> = { ok: true; data: T } | { ok: false; error: unknown };

async function sendSecret<T>(
  request: () => Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<SecretResult<T>> {
  try {
    const { data, error, response } = await request();
    if (response.ok) return { ok: true, data: data as T };
    return { ok: false, error };
  } catch (error) {
    // A network failure, or an answer without a Sync API envelope.
    return { ok: false, error };
  }
}

const optional = (value: string) => value.trim() || null;

/** `PUT /me/password`. The other sessions of the account end; its API tokens keep working. */
export const changeMyPassword = (currentPassword: string, newPassword: string) =>
  sendSecret(() =>
    fetchClient.PUT("/me/password", {
      body: { current_password: currentPassword, new_password: newPassword },
    })
  );

/** `POST /me/tokens`. The answer holds the token value, which the Sync API returns only here. */
export const createMyToken = (name: string, expiresAt: string | null, reason: string) =>
  sendSecret(() =>
    fetchClient.POST("/me/tokens", {
      body: { name: name.trim(), expires_at: expiresAt, reason: optional(reason) },
    })
  );

/** `POST /accounts`, for an Account Manager or administrator. */
export const createAccount = (
  name: string,
  password: string,
  administrator: boolean,
  reason: string
) =>
  sendSecret(() =>
    fetchClient.POST("/accounts", {
      body: { name: name.trim(), password, administrator, reason: optional(reason) },
    })
  );

/** `PUT /accounts/{name}/password`, for an eligible account. Every session of the account ends. */
export const setAccountPassword = (name: string, newPassword: string, reason: string) =>
  sendSecret(() =>
    fetchClient.PUT("/accounts/{name}/password", {
      params: { path: { name } },
      body: { new_password: newPassword, reason: optional(reason) },
    })
  );

/** Handoff sends the recipient password outside the mutation cache. */
export const handoffAccount = (name: string, newPassword: string, reason: string) =>
  sendSecret(() =>
    fetchClient.POST("/accounts/{name}/handoff", {
      params: { path: { name } },
      body: { new_password: newPassword, reason: optional(reason) },
    })
  );

/* ---------- stored credentials ---------- */

/** After a change to a credential, the list of credentials is read again. */
export function useInvalidateCredentials() {
  return useInvalidate();
}

/** `PATCH /credentials/{name}`, for an administrator. The revision of the credential stays. */
export function useDescribeCredential() {
  const invalidate = useInvalidate();
  return $api.useMutation("patch", "/credentials/{name}", { onSettled: invalidate });
}

/**
 * `DELETE /credentials/{name}`, for an administrator. It cannot be reversed. The Sync API answers
 * `409 credential-in-use` while a configuration or a schedule names the credential;
 * `credentialInUse` reads which ones from that error.
 */
export function useDeleteCredential() {
  const invalidate = useInvalidate();
  return $api.useMutation("delete", "/credentials/{name}", { onSettled: invalidate });
}

/**
 * The fields of a credential value. The Sync API accepts three sets: a token; a username and a
 * password; a username and a token. A field that is left out is not sent.
 */
export interface CredentialFields {
  username?: string;
  password?: string;
  token?: string;
}

/*
 * The two requests below carry a credential value, so they call the fetch client directly, as
 * the requests that carry a password do. The caller clears its form after any answer, and
 * invalidates the list with `useInvalidateCredentials`.
 */

/** `POST /credentials`, for an administrator. The answer holds the names of the fields, no value. */
export const createCredential = (
  name: string,
  description: string,
  fields: CredentialFields,
  idempotencyKey: string
) =>
  sendSecret(() =>
    fetchClient.POST("/credentials", {
      params: { header: { "Idempotency-Key": idempotencyKey } },
      body: { name: name.trim(), description: description.trim(), ...fields },
    })
  );

/**
 * `PUT /credentials/{name}/value`, for an administrator. The fields replace the whole stored set,
 * and the revision of the credential goes up by one.
 */
export const setCredentialValue = (
  name: string,
  fields: CredentialFields,
  idempotencyKey: string
) =>
  sendSecret(() =>
    fetchClient.PUT("/credentials/{name}/value", {
      params: { path: { name }, header: { "Idempotency-Key": idempotencyKey } },
      body: fields,
    })
  );

/* ---------- adapters ---------- */

/** After an install or a new adapter source, every list is read again, whatever the answer. */
export function useInvalidateAdapters() {
  return useInvalidate();
}

/**
 * The answer of an install request: the answer of a check or an install (`200`, `201`), the build
 * job that a worker runs (`202`), or the refusal to describe.
 */
export type InstallResult =
  | { kind: "answer"; answer: AdapterAnswer }
  | { kind: "job"; job: BuildJob }
  | { kind: "refused"; error: unknown };

async function sendInstall(
  request: () => Promise<{ data?: unknown; error?: unknown; response: Response }>
): Promise<InstallResult> {
  try {
    const { data, error, response } = await request();
    if (!response.ok) return { kind: "refused", error };
    if (response.status === 202) return { kind: "job", job: data as BuildJob };
    return { kind: "answer", answer: data as AdapterAnswer };
  } catch (error) {
    // A network failure, or an answer without a Sync API envelope.
    return { kind: "refused", error };
  }
}

/** What an install of a `.zip` asks for, besides its bytes. */
export interface ZipInstallOptions {
  reason: string;
  check: boolean;
  /** For a prebuilt file only: accept a name of the list of the image (FR-020, T181). */
  allowReservedName?: boolean;
}

/**
 * `POST /adapters/install/file` (a prebuilt file) or `POST /adapters/install/source` (a source
 * archive), for an administrator. The body is the bytes of the `.zip` the page read, sent as they
 * are with `Content-Type: application/zip`. The fetch client is called directly, so the bytes do not
 * stay in the cache of mutations. A new `idempotencyKey` for each intent: a new check, an install,
 * and the resend with `allowReservedName`.
 */
export function installAdapterZip(
  kind: "file" | "archive",
  bytes: Uint8Array,
  { reason, check, allowReservedName = false }: ZipInstallOptions,
  idempotencyKey: string
): Promise<InstallResult> {
  const common = {
    // The generated type of a raw body is a string; the bytes are sent unchanged.
    body: bytes as unknown as string,
    bodySerializer: (body: unknown) => body as BodyInit,
    headers: { "Content-Type": "application/zip" },
  };
  const header = { "Idempotency-Key": idempotencyKey };
  if (kind === "file") {
    return sendInstall(() =>
      fetchClient.POST("/adapters/install/file", {
        ...common,
        params: {
          query: { reason, check, ...(allowReservedName ? { allow_reserved_name: true } : {}) },
          header,
        },
      })
    );
  }
  return sendInstall(() =>
    fetchClient.POST("/adapters/install/source", {
      ...common,
      params: { query: { reason, check }, header },
    })
  );
}

/** What an install from an adapter source asks for: the body of the route. */
export interface SourceInstallRequest {
  adapterSource: string;
  reference: string;
  directory: string;
  reason: string;
  check: boolean;
}

/**
 * `POST /adapters/install/adapter-source`, for an administrator. It answers a build job, also for
 * a check, which runs on a worker. An empty directory is left out: the project is at the root.
 */
export function installFromAdapterSource(
  { adapterSource, reference, directory, reason, check }: SourceInstallRequest,
  idempotencyKey: string
): Promise<InstallResult> {
  return sendInstall(() =>
    fetchClient.POST("/adapters/install/adapter-source", {
      params: { header: { "Idempotency-Key": idempotencyKey } },
      body: {
        adapter_source: adapterSource,
        reference: reference.trim(),
        ...(directory.trim() ? { directory: directory.trim() } : {}),
        reason: reason.trim(),
        check,
      },
    })
  );
}

/**
 * `POST /adapter-sources`, for an administrator. It carries the token of a private repository, so
 * it calls the fetch client directly, as the requests that carry a password do; the caller clears
 * the token after any answer. The answer holds whether a token is set, never the token.
 */
export const createAdapterSource = (
  name: string,
  address: string,
  token: string | null,
  idempotencyKey: string
) =>
  sendSecret(() =>
    fetchClient.POST("/adapter-sources", {
      params: { header: { "Idempotency-Key": idempotencyKey } },
      body: { name: name.trim(), address: address.trim(), token },
    })
  );

/** Checks a package that is not registered. It writes nothing, so nothing is read again. */
export function useCheckPackage() {
  return $api.useMutation("post", "/configs/validate");
}

/** After a registration, every configuration read is read again; runs are not affected. */
function useInvalidateConfigs() {
  const client = useQueryClient();
  return () =>
    client.invalidateQueries({
      predicate: (query) =>
        typeof query.queryKey[1] === "string" && query.queryKey[1].startsWith("/configs"),
    });
}

/**
 * Registers a package as the next version of a configuration. The caller passes the
 * `Idempotency-Key` header and keeps it for the whole review, so a retry after a lost answer
 * cannot register a second version.
 */
export function useCreateConfigVersion() {
  const invalidate = useInvalidateConfigs();
  return $api.useMutation("post", "/configs/{config_id}/versions", { onSuccess: invalidate });
}

/**
 * Registers a package as a new configuration with its first version. The caller passes the
 * `Idempotency-Key` header and keeps it for the whole review, so a retry after a lost answer
 * cannot register a second configuration.
 */
export function useRegisterConfig() {
  const invalidate = useInvalidateConfigs();
  return $api.useMutation("post", "/configs", { onSuccess: invalidate });
}
