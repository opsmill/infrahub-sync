import { Button, Menu, MenuItem, MenuTrigger, Popover } from "@infrahub/ui";
import { useId, useRef } from "react";
import { cn } from "tailwind-variants";
import { INPUT } from "#/features/runs/form";
import type { Role } from "./RoleDialog";

/**
 * How a role can be handled for this change.
 * - `direct`: the change applies at once.
 * - `request`: the change becomes a request that an administrator decides.
 * - `refused`: the role cannot be chosen, and `note` says why.
 */
export type RoleAvailability = "direct" | "request" | "refused";

export type RoleOption = {
  role: Role;
  label: string;
  /** What a holder of the role can do, in one sentence. */
  does: string;
  /** Whether the account holds the role before this dialog changes anything. */
  held: boolean;
  availability: RoleAvailability;
  /** Why the role cannot be chosen, shown in the menu. */
  note?: string;
};

/**
 * The roles of one account: the chosen roles sit in the field as chips and a menu adds the
 * others. A role that the account holds and that is taken off stays in the field, struck through,
 * with an Undo button, so nobody removes a role by mistake.
 */
export function RolePicker({
  label,
  hint,
  options,
  selected,
  onChange,
}: {
  label: string;
  hint?: string;
  options: RoleOption[];
  selected: readonly Role[];
  onChange: (role: Role, on: boolean) => void;
}) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const chosen = options.filter((option) => selected.includes(option.role));
  const taken = options.filter((option) => option.held && !selected.includes(option.role));
  const addable = options.filter((option) => !option.held && !selected.includes(option.role));
  const needsApproval = options.some(
    (option) => option.availability === "request" && option.held !== selected.includes(option.role)
  );
  const focusAdd = () =>
    requestAnimationFrame(() =>
      box.current?.querySelector<HTMLElement>("[data-role-add]:not([disabled])")?.focus()
    );

  return (
    <fieldset
      aria-describedby={`${id}-does${hint ? ` ${id}-hint` : ""}`}
      className="flex min-w-0 flex-col gap-1.5"
    >
      <legend className="mb-1.5 font-medium text-foreground text-sm">{label}</legend>
      <div ref={box} className={cn(INPUT, "flex min-h-11 flex-wrap items-center gap-1.5 py-1.5")}>
        {chosen.length === 0 && taken.length === 0 && (
          <span className="px-1 text-sm text-subtle-muted">No role</span>
        )}
        {chosen.map((option) => {
          const changed = option.held !== selected.includes(option.role);
          const request = changed && option.availability === "request";
          return (
            <Chip
              key={option.role}
              request={request}
              action={{
                label: `Remove ${option.label}`,
                symbol: "×",
                onClick: () => {
                  onChange(option.role, false);
                  focusAdd();
                },
              }}
            >
              {option.label}
              {request && <span className="text-warning">· needs approval</span>}
            </Chip>
          );
        })}
        {taken.map((option) => (
          <Chip
            key={option.role}
            request={option.availability === "request"}
            action={{
              label: `Undo the removal of ${option.label}`,
              symbol: "Undo",
              onClick: () => onChange(option.role, true),
            }}
          >
            <s className="decoration-subtle">{option.label}</s>
            <span className="text-subtle">
              {option.availability === "request" ? "· needs approval" : "· removed"}
            </span>
          </Chip>
        ))}
        <MenuTrigger>
          <Button
            size="xs"
            variant="outline"
            data-role-add=""
            isDisabled={addable.length === 0}
            aria-label={addable.length === 0 ? "No role left to add" : "Add a role"}
            className="pointer-coarse:min-h-11"
          >
            {addable.length === 0 ? "All roles added" : "Add role"}
          </Button>
          <Popover placement="bottom start" className="bg-content">
            <Menu
              aria-label="Roles to add"
              className="min-w-72 max-w-[min(22rem,90vw)]"
              onAction={(key) => onChange(key as Role, true)}
            >
              {addable.map((option) => (
                <MenuItem
                  key={option.role}
                  id={option.role}
                  textValue={option.label}
                  isDisabled={option.availability === "refused"}
                >
                  <span className="flex flex-col gap-0.5 py-0.5">
                    <span className="text-sm">{option.label}</span>
                    <span className="text-pretty text-subtle text-xs">
                      {option.availability === "refused" ? option.note : option.does}
                    </span>
                  </span>
                </MenuItem>
              ))}
            </Menu>
          </Popover>
        </MenuTrigger>
      </div>
      <ul id={`${id}-does`} className="flex flex-col gap-0.5 text-pretty text-subtle text-xs">
        {chosen.length === 0 ? (
          <li>Every account can view runs and run syncs. A role adds management actions.</li>
        ) : (
          chosen.map((option) => (
            <li key={option.role}>
              <span className="text-foreground">{option.label}</span> {lowerFirst(option.does)}
            </li>
          ))
        )}
      </ul>
      {hint && (
        <p id={`${id}-hint`} className="text-pretty text-subtle text-xs">
          {hint}
        </p>
      )}
      {needsApproval && (
        <output className="block text-pretty text-warning text-xs">
          Roles marked “needs approval” go to an administrator, who decides. Nothing changes until
          then.
        </output>
      )}
    </fieldset>
  );
}

const lowerFirst = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

function Chip({
  children,
  request,
  action,
}: {
  children: React.ReactNode;
  request: boolean;
  action: { label: string; symbol: string; onClick: () => void };
}) {
  return (
    <span
      className={cn(
        "inline-flex min-h-7 items-center gap-1 rounded-full bg-muted py-0.5 pr-1 pl-3 text-foreground text-xs pointer-coarse:min-h-9",
        request
          ? "border border-amber-700 border-dashed"
          : "shadow-[0_0_0_1px_rgb(0_0_0/0.08)] dark:shadow-[0_0_0_1px_rgb(255_255_255/0.12)]"
      )}
    >
      {children}
      <button
        type="button"
        aria-label={action.label}
        onClick={action.onClick}
        className={cn(
          "relative grid h-5 min-w-5 place-items-center rounded-full px-1 text-subtle transition-colors duration-150 ease-out before:absolute before:-inset-x-1 before:-inset-y-2.5 focus-visible:outline-2 focus-visible:outline-foreground focus-visible:outline-offset-1 active:scale-[0.97] motion-reduce:transition-none pointer-coarse:h-8 pointer-coarse:min-w-8 [@media(hover:hover)]:hover:text-foreground",
          action.symbol.length > 1 && "text-xs underline underline-offset-2"
        )}
      >
        <span aria-hidden="true">{action.symbol}</span>
      </button>
    </span>
  );
}
