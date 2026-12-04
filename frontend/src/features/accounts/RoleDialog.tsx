import { useState } from "react";
import { useChangeRole } from "#/api/actions";
import type { components } from "#/api/types.generated";
import { announce } from "#/components/announcer";
import { AccountError } from "#/features/accounts/shared";
import { DialogFrame, Field, INPUT } from "#/features/runs/form";

type Role = components["schemas"]["Role"];
const roleLabels = {
  viewer: "Viewer",
  "configuration-manager": "Configuration Manager",
  "adapter-manager": "Adapter Manager",
  "credential-manager": "Credential Manager",
  planner: "Planner",
  approver: "Approver",
  applier: "Applier",
  "account-manager": "Account Manager",
} satisfies Record<Role, string>;

export const accessLabel = (key: string) =>
  key
    .split("-")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");

export function RoleDialog({
  account,
  onClose,
  requester,
}: {
  requester: components["schemas"]["PrincipalResource"];
  account: components["schemas"]["AccountResource"];
  onClose: () => void;
}) {
  const [role, setRole] = useState<Role>("viewer");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const pendingReview =
    !requester.administrator &&
    (requester.actor === account.name || !requester.roles?.includes(role));
  const mutation = useChangeRole();
  const action = account.roles?.includes(role) ? "revoke" : "grant";
  const title = `Change a role for ${account.name}`;
  return (
    <DialogFrame
      isOpen
      onOpenChange={(open) => !open && onClose()}
      title={title}
      ariaLabel={title}
      description={
        pendingReview
          ? "An independent administrator must approve this request before the role changes."
          : "The change takes effect on the account’s next request."
      }
      error={mutation.error ? <AccountError error={mutation.error} /> : undefined}
      submitLabel={
        pendingReview
          ? `Request ${action} of ${roleLabels[role]}`
          : `${action === "grant" ? "Grant" : "Revoke"} ${roleLabels[role]}`
      }
      pendingLabel="Changing role"
      isPending={mutation.isPending}
      onSubmit={() =>
        mutation.mutate(
          {
            params: {
              path: { name: account.name },
              header: { "Idempotency-Key": key },
            },
            body: { role, action },
          },
          {
            onSuccess: (result) => {
              announce(
                result.state === "pending"
                  ? `Requested ${result.action} of ${roleLabels[role]} for ${result.name}. Pending administrator review.`
                  : `${roleLabels[role]} ${result.action === "grant" ? "granted to" : "removed from"} ${result.name}.`
              );
              onClose();
            },
          }
        )
      }
    >
      <Field id="account-role" label="Role">
        <select
          id="account-role"
          className={INPUT}
          value={role}
          onChange={(event) => {
            setRole(event.target.value as Role);
            setKey(crypto.randomUUID());
            mutation.reset();
          }}
        >
          {Object.entries(roleLabels).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </Field>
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
