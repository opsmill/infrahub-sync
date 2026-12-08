/*
 * The two forms of an adapter source on the Adapters page: "Add an adapter source", whose name the
 * page computes from the address, and the install from one adapter source at a tag or a commit.
 */
import { Button } from "@infrahub/ui";
import { useId, useState } from "react";
import { cn } from "tailwind-variants";

import {
  createAdapterSource,
  installFromAdapterSource,
  useInvalidateAdapters,
} from "#/api/actions";
import type { AdapterSource } from "#/api/types";
import { announce } from "#/components/announcer";
import { FOCUS_RAC } from "#/components/classes";
import {
  addressProblem,
  isOpsmillAddress,
  OPSMILL_ADDRESS,
  type SideSource,
  SOURCE_NAME_PATTERN,
  sourceNameOf,
} from "#/domain/adapters";
import { FormProblem } from "#/features/accounts/shared";
import { Field, INPUT } from "#/features/runs/form";

import type { InstallOutcome } from "./AnswerPanel";
import { Actions, AdapterRefusal, answerTitle, ReasonInput } from "./parts";

const TEXT_INPUT = {
  autoComplete: "off",
  autoCapitalize: "none",
  spellCheck: false,
  "data-1p-ignore": true,
} as const;

/** "Add the OpsMill repository": the OpsMill repository as a public adapter source, in one press. */
export function useAddOpsmill(
  saved: readonly AdapterSource[],
  onAdded: (s: AdapterSource) => void
) {
  const invalidate = useInvalidateAdapters();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>();
  async function add() {
    if (pending) return;
    setPending(true);
    setError(undefined);
    const name = sourceNameOf(
      OPSMILL_ADDRESS,
      saved.map((s) => s.name)
    );
    const result = await createAdapterSource(name, OPSMILL_ADDRESS, null, crypto.randomUUID());
    setPending(false);
    void invalidate();
    if (!result.ok) {
      setError(result.error);
      return;
    }
    announce(`Adapter source ${result.data.name} saved.`);
    onAdded(result.data);
  }
  return { add, pending, error };
}

type SourceProblem = { field: "name" | "address" | "token"; text: string };

/**
 * "Add an adapter source". The name follows the address until the administrator types in it. The
 * token is a password input, cleared after each answer; the page keeps it nowhere else.
 */
export function AddSourceForm({
  saved,
  onAdded,
  onCancel,
}: {
  saved: readonly AdapterSource[];
  onAdded: (source: AdapterSource) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const invalidate = useInvalidateAdapters();
  const taken = saved.map((s) => s.name);
  const [address, setAddress] = useState("");
  const [name, setName] = useState("");
  const [nameEdited, setNameEdited] = useState(false);
  const [access, setAccess] = useState<"token" | "public">("token");
  const [token, setToken] = useState("");
  const [problem, setProblem] = useState<SourceProblem>();
  const [error, setError] = useState<unknown>();
  const [pending, setPending] = useState(false);
  const opsmill = useAddOpsmill(saved, onAdded);
  const hasOpsmill = saved.some((s) => isOpsmillAddress(s.address));
  const busy = pending || opsmill.pending;

  const touch = () => {
    setProblem(undefined);
    setError(undefined);
  };

  function check(): SourceProblem | undefined {
    const n = name.trim();
    const a = addressProblem(address);
    if (a) return { field: "address", text: a };
    if (!SOURCE_NAME_PATTERN.test(n))
      return {
        field: "name",
        text: "Start the name with a lowercase letter, then use lowercase letters, digits and hyphens: 63 characters at most.",
      };
    if (taken.includes(n)) return { field: "name", text: `An adapter source named ${n} exists.` };
    if (access === "token" && !token) {
      return { field: "token", text: "Type the token, or choose a public repository." };
    }
    return undefined;
  }

  async function save() {
    if (busy) return;
    setError(undefined);
    const found = check();
    setProblem(found);
    if (found) {
      document.getElementById(`${id}-${found.field}`)?.focus();
      return;
    }
    setPending(true);
    const result = await createAdapterSource(
      name,
      address,
      access === "token" ? token : null,
      crypto.randomUUID()
    );
    // No token is kept after the request, whatever the answer.
    setToken("");
    setPending(false);
    void invalidate();
    if (!result.ok) {
      setError(result.error);
      return;
    }
    announce(`Adapter source ${result.data.name} saved.`);
    onAdded(result.data);
  }

  const describedBy = (field: SourceProblem["field"], hint = true) =>
    [hint && `${id}-${field}-hint`, problem?.field === field && `${id}-problem`]
      .filter(Boolean)
      .join(" ") || undefined;

  return (
    <form
      className="flex flex-col gap-4"
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        if (!busy) onCancel();
      }}
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <p className="-mt-2 max-w-[90ch] text-pretty text-foreground-muted text-xs">
        A Git repository that holds adapter projects. The Sync API reads it at a tag or a commit and
        installs the adapter. The token is stored encrypted and no page shows it. Escape cancels.
      </p>
      {!hasOpsmill && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl bg-content-muted px-3 py-2 text-[13px]">
          <span className="text-foreground-muted">
            The maintained adapters are released in the OpsMill repository.
          </span>
          <Button
            size="xs"
            variant="outline"
            className={cn(FOCUS_RAC, "pointer-coarse:min-h-11")}
            isDisabled={busy}
            isPending={opsmill.pending}
            onPress={() => void opsmill.add()}
          >
            Add the OpsMill repository
          </Button>
        </div>
      )}
      {opsmill.error !== undefined && <AdapterRefusal error={opsmill.error} />}
      <fieldset
        disabled={busy}
        className="m-0 grid min-w-0 gap-4 border-0 p-0 md:grid-cols-[minmax(0,1fr)_minmax(0,18rem)]"
      >
        <Field
          id={`${id}-address`}
          label="Repository address"
          hint="HTTPS only. The address cannot be changed later."
        >
          <input
            id={`${id}-address`}
            type="url"
            className={cn(INPUT, "font-mono")}
            value={address}
            maxLength={2048}
            onChange={(e) => {
              setAddress(e.target.value);
              if (!nameEdited) setName(sourceNameOf(e.target.value, taken));
              touch();
            }}
            {...TEXT_INPUT}
            aria-invalid={problem?.field === "address" ? true : undefined}
            aria-describedby={describedBy("address")}
            placeholder="https://git.example.com/network/sync-adapters.git"
          />
        </Field>
        <Field
          id={`${id}-name`}
          label="Name"
          hint="Filled in from the address: organization and repository. Change it now if you want; it cannot be changed later."
        >
          <input
            id={`${id}-name`}
            className={cn(INPUT, "font-mono")}
            value={name}
            maxLength={63}
            onChange={(e) => {
              setName(e.target.value);
              setNameEdited(true);
              touch();
            }}
            {...TEXT_INPUT}
            aria-invalid={problem?.field === "name" ? true : undefined}
            aria-describedby={describedBy("name")}
            placeholder="acme-adapters"
          />
        </Field>
        <fieldset className="m-0 min-w-0 border-0 p-0 md:col-span-2">
          <legend className="mb-1.5 p-0 font-medium text-foreground text-sm">Access</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            {(
              [
                ["token", "Private: needs a token"],
                ["public", "Public repository, no token"],
              ] as const
            ).map(([value, label]) => (
              <label
                key={value}
                className="flex min-h-8 cursor-pointer items-center gap-2 rounded-md text-sm pointer-coarse:min-h-11 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring"
              >
                <input
                  type="radio"
                  name={`${id}-access`}
                  className="size-4 accent-accent outline-none"
                  checked={access === value}
                  onChange={() => {
                    setAccess(value);
                    setToken("");
                    touch();
                  }}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        {access === "token" && (
          <div className="md:col-span-2">
            <Field
              id={`${id}-token`}
              label="Token"
              hint="Read access to the repository is enough. The token never leaves the Sync API."
            >
              <input
                id={`${id}-token`}
                type="password"
                className={cn(INPUT, "font-mono")}
                value={token}
                maxLength={4096}
                onChange={(e) => {
                  setToken(e.target.value);
                  touch();
                }}
                autoComplete="new-password"
                spellCheck={false}
                data-1p-ignore
                data-lpignore="true"
                aria-invalid={problem?.field === "token" ? true : undefined}
                aria-describedby={describedBy("token")}
              />
            </Field>
          </div>
        )}
      </fieldset>
      {problem ? (
        <FormProblem id={`${id}-problem`}>{problem.text}</FormProblem>
      ) : (
        error !== undefined && <AdapterRefusal error={error} />
      )}
      <Actions>
        <Button
          variant="ghost"
          size="sm"
          className="max-sm:h-11"
          isDisabled={busy}
          onPress={onCancel}
        >
          Cancel
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="sm"
          className="max-sm:h-11"
          isPending={pending}
        >
          Save the source
        </Button>
      </Actions>
      <span className="sr-only" aria-live="polite">
        {pending ? "Saving the adapter source" : ""}
      </span>
    </form>
  );
}

/** What the install form starts with: the tag and directory of an update, or of a failed job. */
export interface InstallPreset {
  tag: string;
  directory: string;
  /** True when `tag` stops before the version, so the form refuses it as it is. */
  tagIsPrefix: boolean;
}

type InstallProblem = { field: "source" | "tag" | "dir"; text: string };

/**
 * The install from one adapter source: "Check" sends the check, "Install without a check" the
 * install. The Sync API answers in the request; the page shows the answer in place of the form.
 * A refusal stays next to the form, so the tag can be changed.
 */
export function SourceInstall({
  source,
  preset,
  onClose,
  onAnswer,
}: {
  source?: SideSource;
  preset?: InstallPreset;
  onClose: () => void;
  onAnswer: (outcome: InstallOutcome) => void;
}) {
  const id = useId();
  const [sourceName, setSourceName] = useState("");
  const [tag, setTag] = useState(preset?.tag ?? "");
  const [directory, setDirectory] = useState(preset?.directory ?? "");
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<InstallProblem>();
  const [error, setError] = useState<unknown>();
  const [pending, setPending] = useState(false);

  async function go(check: boolean) {
    if (pending) return;
    const t = tag.trim();
    let found: InstallProblem | undefined;
    const name = source?.name ?? sourceName.trim();
    if (!SOURCE_NAME_PATTERN.test(name))
      found = { field: "source", text: "Enter the name of a saved adapter source." };
    else if (!t) found = { field: "tag", text: "Type the tag or the commit to read." };
    else if (preset?.tagIsPrefix && preset.tag && t === preset.tag)
      found = { field: "tag", text: `Type the version after ${preset.tag}.` };
    else if (!directory.trim())
      found = {
        field: "dir",
        text: "Type the directory of the adapter project, for example adapters/netbox.",
      };
    setProblem(found);
    setError(undefined);
    if (found) {
      document.getElementById(`${id}-${found.field}`)?.focus();
      return;
    }
    setPending(true);
    const request = {
      adapterSource: name,
      reference: t,
      directory: directory.trim(),
      reason,
      check,
    };
    const result = await installFromAdapterSource(request, crypto.randomUUID());
    setPending(false);
    if (result.kind === "answer") {
      announce(`${answerTitle(result.answer)}.`);
      onAnswer({ request, answer: result.answer });
    } else {
      setError(result.error);
    }
  }

  const touch = () => {
    setProblem(undefined);
    setError(undefined);
  };

  return (
    <form
      className="flex flex-col gap-4"
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        if (!pending) onClose();
      }}
      onSubmit={(e) => {
        e.preventDefault();
        void go(true);
      }}
    >
      <p className="-mt-2 max-w-[90ch] text-pretty text-foreground-muted text-xs [overflow-wrap:anywhere]">
        The Sync API reads{" "}
        <span className="font-mono">{source?.address || "the saved repository"}</span> at the tag or
        the commit. A check reads the declaration and checks the configurations; it installs
        nothing. Escape cancels.
      </p>
      <fieldset
        disabled={pending}
        className="m-0 grid min-w-0 gap-4 border-0 p-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]"
      >
        {!source && (
          <Field
            id={`${id}-source`}
            label="Adapter source name"
            hint="Use the name of a source saved by an administrator."
          >
            <input
              id={`${id}-source`}
              className={cn(INPUT, "font-mono")}
              value={sourceName}
              maxLength={63}
              onChange={(e) => {
                setSourceName(e.target.value);
                touch();
              }}
              {...TEXT_INPUT}
              aria-invalid={problem?.field === "source" || undefined}
              aria-describedby={`${id}-source-hint`}
            />
          </Field>
        )}
        <Field
          id={`${id}-tag`}
          label="Tag or commit"
          hint={
            preset?.tagIsPrefix && preset.tag
              ? `Type the version after ${preset.tag}. A branch is not read.`
              : "A tag, such as adapters/netbox/1.5.0, or a full commit SHA. A branch is not read."
          }
        >
          <input
            id={`${id}-tag`}
            className={cn(INPUT, "font-mono")}
            value={tag}
            maxLength={255}
            onChange={(e) => {
              setTag(e.target.value);
              touch();
            }}
            onFocus={(e) => {
              const end = e.currentTarget.value.length;
              e.currentTarget.setSelectionRange(end, end);
            }}
            {...TEXT_INPUT}
            aria-invalid={problem?.field === "tag" ? true : undefined}
            aria-describedby={`${id}-tag-hint`}
          />
        </Field>
        <Field
          id={`${id}-dir`}
          label="Directory"
          hint="The directory of the adapter project in the repository, for example adapters/netbox."
        >
          <input
            id={`${id}-dir`}
            className={cn(INPUT, "font-mono")}
            value={directory}
            maxLength={1024}
            onChange={(e) => {
              setDirectory(e.target.value);
              touch();
            }}
            {...TEXT_INPUT}
            aria-invalid={problem?.field === "dir" ? true : undefined}
            aria-describedby={`${id}-dir-hint`}
          />
        </Field>
        <div className="md:col-span-2">
          <ReasonInput
            id={`${id}-reason`}
            value={reason}
            onChange={(v) => {
              setReason(v);
              touch();
            }}
          />
        </div>
      </fieldset>
      {problem ? (
        <FormProblem id={`${id}-problem`}>{problem.text}</FormProblem>
      ) : (
        error !== undefined && <AdapterRefusal error={error} />
      )}
      <Actions>
        <Button
          variant="ghost"
          size="sm"
          className="max-sm:h-11"
          isDisabled={pending}
          onPress={onClose}
        >
          Cancel
        </Button>
        <Button
          variant="outline"
          size="sm"
          className="max-sm:h-11"
          isDisabled={pending}
          onPress={() => void go(false)}
        >
          Install without a check
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="sm"
          className="max-sm:h-11"
          isPending={pending}
        >
          Check
        </Button>
      </Actions>
      <span className="sr-only" aria-live="polite">
        {pending ? "Sending the request" : ""}
      </span>
    </form>
  );
}
