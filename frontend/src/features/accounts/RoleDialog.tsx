import { useRef, useState } from "react";
import { useChangeRole } from "#/api/actions";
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
 * - Creating an account: an administrator grants any role, and an Account Manager grants only
 *   the roles it holds.
 * - Changing an account: an administrator changes any role; an Account Manager changes the roles
 *   it holds directly, and a change to any other role, or to its own account, becomes a request.
 */
export function roleOptions(
  requester: Principal,
  held: readonly Role[],
  account?: { name: string }
): RoleOption[] {
  return allRoles.map((role) => {
    const base = {
      role,
      label: roleLabels[role],
      does: roleDescriptions[role],
      held: held.includes(role),
    };
    if (requester.administrator) return { ...base, availability: "direct" };
    const holds = requester.roles?.includes(role) ?? false;
    if (!account) {
      return holds
        ? { ...base, availability: "direct" }
        : {
            ...base,
            availability: "refused",
            note: "Only an administrator, or an Account Manager who holds this role, can grant it when creating an account.",
          };
    }
    return {
      ...base,
      availability: holds && requester.actor !== account.name ? "direct" : "request",
    };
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
  const held = account.roles ?? [];
  const [selected, setSelected] = useState<Role[]>(held);
  /** One key for each change, kept while the dialog is open, so a second click repeats the request. */
  const keys = useRef(new Map<string, string>());
  const mutation = useChangeRole();
  const options = roleOptions(requester, held, account);
  const changes: Change[] = options.flatMap((option) => {
    const on = selected.includes(option.role);
    if (on === option.held) return [];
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
    for (const change of changes) {
      try {
        const result = await mutation.mutateAsync({
          params: { path: { name: account.name }, header: { "Idempotency-Key": keyFor(change) } },
          body: { role: change.role, action: change.action },
        });
        const label = roleLabels[change.role];
        done.push(
          result.state === "pending"
            ? `Requested ${result.action} of ${label} for ${result.name}. Pending administrator review.`
            : `${label} ${result.action === "grant" ? "granted to" : "removed from"} ${result.name}.`
        );
      } catch {
        // The failure shows in the dialog. The changes that went through stay done: the account
        // is read again, so the picker no longer lists them as changes.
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
          : "Every account can view runs and run syncs. A role adds management actions. A change takes effect on the account’s next request."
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
