import { useRef, useState } from "react";
import { useChangeRole } from "#/api/actions";
import { getToken } from "#/api/token";
import type { components } from "#/api/types.generated";
import { announce } from "#/components/announcer";
import { AccountError } from "#/features/accounts/shared";
import { DialogFrame } from "#/features/runs/form";
import { type RoleOption, RolePicker } from "./RolePicker";

export type Role = components["schemas"]["Role"];
export const roleLabels = {
  "configuration-manager": "Configuration Manager",
  "adapter-manager": "Adapter Manager",
  "credential-manager": "Credential Manager",
  "account-manager": "Account Manager",
} satisfies Record<Role, string>;

/** What a holder of each role can do, as one sentence that starts with a capital letter. */
export const roleDescriptions = {
  "configuration-manager": "Registers sync configurations and adds versions.",
  "adapter-manager": "Installs adapters from an adapter source.",
  "credential-manager": "Creates, changes and deletes stored credentials.",
  "account-manager": "Creates ordinary accounts and manages their roles.",
} satisfies Record<Role, string>;

export const allRoles = Object.keys(roleLabels) as Role[];

export const accessLabel = (key: string) =>
  key
    .split("-")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");

type Principal = components["schemas"]["PrincipalResource"];

/**
 * The roles a person can choose in the picker, and what happens to each choice.
 * - An administrator changes any role at once.
 * - Any other account changes at once only a role that it holds, on an account that is not its own.
 *   A change to any other role becomes a request that an administrator decides. A new account is
 *   not the creator's own account.
 * - A grant that would apply at once but that the account lists in `handoff_required_for` waits for
 *   an administrator's credential handoff, so it cannot be chosen.
 */
export function roleOptions(
  requester: Principal,
  held: readonly Role[],
  account?: { name: string; handoff_required_for?: readonly string[] }
): RoleOption[] {
  return allRoles.map((role) => {
    const holds = requester.roles?.includes(role) ?? false;
    const own = account !== undefined && requester.actor === account.name;
    const direct = requester.administrator || (holds && !own);
    const base = {
      role,
      label: roleLabels[role],
      does: roleDescriptions[role],
      held: held.includes(role),
    };
    if (direct && !base.held && account?.handoff_required_for?.includes(role)) {
      return {
        ...base,
        availability: "handoff",
        note: "Complete the credential handoff first: an account that may know this account’s password does not hold this role.",
      };
    }
    return { ...base, availability: direct ? "direct" : "request" };
  });
}

type Change = { role: Role; action: "grant" | "revoke"; request: boolean };

export function RoleDialog({
  account,
  onClose,
  requester,
}: {
  requester: Principal;
  account: components["schemas"]["AccountResource"];
  onClose: () => void;
}) {
  /**
   * The roles the account holds. `account` is read when the dialog opens, so a change that takes
   * effect here updates this list while the dialog stays open, as after a failure.
   */
  const [held, setHeld] = useState<Role[]>(account.roles ?? []);
  const [selected, setSelected] = useState<Role[]>(held);
  /** The roles whose request went to an administrator: no longer a change, and not sent again. */
  const [sent, setSent] = useState<Role[]>([]);
  /** One key for each change, kept while the dialog is open, so a second click repeats the request. */
  const keys = useRef(new Map<string, string>());
  const mutation = useChangeRole();
  const options = roleOptions(requester, held, account).map((option) =>
    sent.includes(option.role)
      ? {
          ...option,
          availability: "sent" as const,
          note: "Request sent. An administrator decides.",
        }
      : option
  );
  const changes: Change[] = options.flatMap((option) => {
    const on = selected.includes(option.role);
    if (on === option.held || option.availability === "sent") return [];
    return [
      {
        role: option.role,
        action: on ? ("grant" as const) : ("revoke" as const),
        request: option.availability === "request",
      },
    ];
  });
  const requests = changes.filter((change) => change.request).length;
  const title = `Change the roles of ${account.name}`;
  const keyFor = ({ role, action }: Change) => {
    const id = `${role}:${action}`;
    const known = keys.current.get(id);
    if (known) return known;
    const created = crypto.randomUUID();
    keys.current.set(id, created);
    return created;
  };

  async function submit() {
    const done: string[] = [];
    // The batch belongs to the session that sent it: it stops if another tab signs in as another account.
    const session = getToken();
    // Removals first, so that a swap that stops half way never leaves more access than either set.
    const ordered = [...changes].sort(
      (a, b) => Number(a.action === "grant") - Number(b.action === "grant")
    );
    for (const change of ordered) {
      if (getToken() !== session) {
        announce(
          [...done, "The signed-in account changed, so the other role changes were not sent."].join(
            " "
          )
        );
        onClose();
        return;
      }
      try {
        const result = await mutation.mutateAsync({
          params: { path: { name: account.name }, header: { "Idempotency-Key": keyFor(change) } },
          body: { role: change.role, action: change.action },
        });
        if (result.state !== "pending") {
          // The change took effect: it is no longer a change, and a later change of the same role
          // is a new request with a new key.
          setHeld((current) =>
            change.action === "grant"
              ? [...current.filter((r) => r !== change.role), change.role]
              : current.filter((r) => r !== change.role)
          );
        } else {
          setSent((current) => [...current, change.role]);
        }
        keys.current.delete(`${change.role}:${change.action}`);
        const label = roleLabels[change.role];
        done.push(
          result.state === "pending"
            ? `Requested ${result.action} of ${label} for ${result.name}. Pending administrator review.`
            : `${label} ${result.action === "grant" ? "granted to" : "removed from"} ${result.name}.`
        );
      } catch {
        // The failure shows in the dialog. The changes that took effect, and the requests that
        // were sent, are no longer listed as changes; the failed change keeps its key, so a second
        // submit repeats it.
        if (done.length) announce(done.join(" "));
        return;
      }
    }
    announce(done.join(" "));
    onClose();
  }

  return (
    <DialogFrame
      isOpen
      onOpenChange={(open) => !open && onClose()}
      title={title}
      ariaLabel={title}
      description={
        requests
          ? "An independent administrator must approve the marked changes before the roles change."
          : "Every account can view runs and run syncs. Each management action needs its role or the administrator level. A change takes effect on the account’s next request."
      }
      error={mutation.error ? <AccountError error={mutation.error} /> : undefined}
      submitLabel={
        changes.length === 0
          ? "Save roles"
          : requests === 0
            ? "Save roles"
            : requests === changes.length
              ? "Request role changes"
              : "Save and request changes"
      }
      pendingLabel="Changing roles"
      isPending={mutation.isPending}
      isDisabled={changes.length === 0}
      disabledReason={changes.length === 0 ? "Change a role to save." : undefined}
      onSubmit={submit}
    >
      <RolePicker
        label="Roles"
        options={options}
        selected={selected}
        onChange={(role, on) => {
          setSelected((current) =>
            on ? [...current.filter((r) => r !== role), role] : current.filter((r) => r !== role)
          );
          mutation.reset();
        }}
      />
    </DialogFrame>
  );
}

export function HandoffStatus({ rights }: { rights?: string[] }) {
  if (!rights?.length) return null;
  return (
    <p className="text-warning">
      An administrator must complete credential handoff before granting{" "}
      {rights.map(accessLabel).join(", ")}.
    </p>
  );
}
