import { useId } from "react";
import { cn } from "tailwind-variants";
import type { Role } from "./RoleDialog";

/**
 * How a change to a role is handled.
 * - `direct`: the change applies at once.
 * - `request`: the change becomes a request that an administrator decides.
 * - `handoff`: the grant waits for an administrator's credential handoff and cannot be chosen;
 *   `note` says why.
 * - `sent`: a request for this role went to an administrator; the role cannot change until then.
 */
export type RoleAvailability = "direct" | "request" | "handoff" | "sent";

export type RoleOption = {
  role: Role;
  label: string;
  /** What a holder of the role can do, in one sentence. */
  does: string;
  /** Whether the account holds the role before this dialog changes anything. */
  held: boolean;
  availability: RoleAvailability;
  /** Why the role cannot be chosen, shown in place of its description. */
  note?: string;
};

/**
 * Every role as one row with its description. Pressing a row turns the role on or off. A role that
 * is on shows a filled check. A change that an administrator must decide gets a dashed outline and
 * the words "needs approval".
 */
export function RolePicker({
  label,
  options,
  selected,
  onChange,
}: {
  label: string;
  options: RoleOption[];
  selected: readonly Role[];
  onChange: (role: Role, on: boolean) => void;
}) {
  const id = useId();
  const needsApproval = options.some(
    (option) =>
      (option.availability === "request" || option.availability === "sent") &&
      option.held !== selected.includes(option.role)
  );
  return (
    <fieldset
      aria-describedby={needsApproval ? `${id}-approval` : undefined}
      className="flex min-w-0 flex-col gap-2"
    >
      <legend className="mb-1.5 font-medium text-foreground text-sm">{label}</legend>
      <ul className="flex flex-col gap-1.5">
        {options.map((option) => {
          const on = selected.includes(option.role);
          const sent = option.availability === "sent";
          const blocked = sent || (option.availability === "handoff" && !on);
          const changed = option.held !== on;
          const request = changed && (option.availability === "request" || sent);
          const status = sent
            ? "request sent"
            : request
              ? "needs approval"
              : changed
                ? on
                  ? "new"
                  : "removed"
                : null;
          return (
            <li key={option.role}>
              <button
                type="button"
                aria-pressed={on}
                disabled={blocked}
                onClick={() => onChange(option.role, !on)}
                className={cn(
                  "flex w-full touch-manipulation items-start gap-3 rounded-lg px-3 py-2.5 text-left transition-[background-color,box-shadow] duration-150 ease-out focus-visible:outline-2 focus-visible:outline-foreground focus-visible:outline-offset-2 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60 motion-reduce:transition-none pointer-coarse:min-h-11 [@media(hover:hover)]:enabled:hover:bg-muted",
                  request
                    ? "bg-muted outline-1 outline-amber-700 outline-dashed -outline-offset-1"
                    : "shadow-[0_0_0_1px_rgb(0_0_0/0.1)] dark:shadow-[0_0_0_1px_rgb(255_255_255/0.14)]",
                  on && !request && "bg-muted"
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full text-xs transition-colors duration-150 ease-out motion-reduce:transition-none",
                    on
                      ? "bg-foreground text-background"
                      : "text-subtle shadow-[0_0_0_1px_rgb(0_0_0/0.25)] dark:shadow-[0_0_0_1px_rgb(255_255_255/0.3)]"
                  )}
                >
                  {on ? "✓" : "+"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-foreground text-sm">
                    {option.label}
                    {status && (
                      <span
                        className={cn("ml-1.5 text-xs", request ? "text-warning" : "text-subtle")}
                      >
                        · {status}
                      </span>
                    )}
                  </span>
                  <span className="block text-pretty text-subtle text-xs">
                    {blocked && option.note ? option.note : option.does}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {needsApproval && (
        <output id={`${id}-approval`} className="block text-pretty text-warning text-xs">
          Changes marked “needs approval” go to an administrator, who decides, and apply only once
          approved. The other changes apply at once.
        </output>
      )}
    </fieldset>
  );
}
