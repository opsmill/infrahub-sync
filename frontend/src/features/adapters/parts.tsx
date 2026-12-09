/*
 * The parts of the Adapters page that its forms share: the frame of a form in the list, the reason,
 * and the answers and refusals of the Sync API.
 */
import { Link } from "@tanstack/react-router";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from "react";

import { describeAdapterError } from "#/api/queries";
import type { AdapterAnswer } from "#/api/types";
import { StateIcon } from "#/components/icons";
import { Notice } from "#/components/page";
import { Field, INPUT } from "#/features/runs/form";

/** True with a mouse or a trackpad. A phone keyboard must not cover a form that just opened. */
const finePointer = () =>
  typeof window !== "undefined" &&
  typeof window.matchMedia === "function" &&
  window.matchMedia("(pointer: fine)").matches;

/**
 * A form or a review in the list, above the first row or under the row it changes, with the left
 * line of the credential form. When it opens, the focus moves to its first field, or to its title on
 * a touch screen. Escape calls `onEscape`, unless a field inside already handled it.
 */
export function InListFrame({
  title,
  children,
  onEscape,
}: {
  title: ReactNode;
  children: ReactNode;
  /** Undefined while a request runs: Escape then does nothing. */
  onEscape?: () => void;
}) {
  const ref = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useEffect(() => {
    const frame = ref.current;
    if (!frame) return;
    frame.scrollIntoView?.({ block: "nearest" });
    const field = finePointer()
      ? frame.querySelector<HTMLElement>(
          "input:not([type=hidden]):not([type=file]):not(:disabled), select:not(:disabled)"
        )
      : null;
    (field ?? heading.current)?.focus({ preventScroll: true });
  }, []);
  return (
    <section
      ref={ref}
      aria-labelledby={`${id}-title`}
      className="flex scroll-mt-20 flex-col gap-4 border-ring border-l-2 px-4 py-4"
      onKeyDown={(e: KeyboardEvent) => {
        if (e.key !== "Escape" || e.defaultPrevented || !onEscape) return;
        e.preventDefault();
        onEscape();
      }}
    >
      <h2
        id={`${id}-title`}
        ref={heading}
        tabIndex={-1}
        className="font-semibold text-sm outline-none [overflow-wrap:anywhere]"
      >
        {title}
      </h2>
      {children}
    </section>
  );
}

export function Actions({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-2 sm:flex-row sm:justify-end">{children}</div>;
}

export function ReasonInput({
  id,
  value,
  onChange,
  invalid,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  invalid?: boolean;
}) {
  return (
    <Field
      id={id}
      label="Reason"
      hint="Optional. Kept in the history of the adapter and in the audit log, for example the issue the version fixes."
    >
      <input
        id={id}
        className={INPUT}
        value={value}
        maxLength={512}
        onChange={(e) => onChange(e.target.value)}
        autoComplete="off"
        aria-invalid={invalid ? true : undefined}
        aria-describedby={`${id}-hint`}
      />
    </Field>
  );
}

export function Pending({ children }: { children: string }) {
  return (
    <p className="flex items-center gap-2 text-foreground-muted text-sm" aria-live="polite">
      <StateIcon state="running" className="size-3.5 text-accent" />
      {children}
    </p>
  );
}

/** The refusal of an adapter request, next to the button that sent it. */
export function AdapterRefusal({
  error,
  adapter,
}: {
  error: unknown;
  adapter?: { name: string; version: string } | null;
}) {
  const d = describeAdapterError(error, adapter ?? undefined);
  return (
    <Notice tone="danger" role="alert" title={d.title}>
      {d.detail && <p className="text-pretty text-foreground-muted">{d.detail}</p>}
      {d.codeLine && <p className="font-mono text-subtle text-xs">{d.codeLine}</p>}
    </Notice>
  );
}

const versionsText = (c: AdapterAnswer["configurations_not_valid"][number]) =>
  c.versions
    .map(
      (v) =>
        `version ${v.registry_version}${v.latest ? " (latest)" : ""}${
          v.schedules?.length ? `, used by ${v.schedules.map((s) => s.name).join(", ")}` : ""
        }`
    )
    .join(" · ");

/** The title of the answer of a check or an install, which the page also announces. */
export function answerTitle(answer: AdapterAnswer): string {
  const { name, version } = answer.adapter;
  return answer.check
    ? `Check passed: ${name} ${version} can be installed`
    : answer.history_id
      ? `${name} ${version} is active`
      : `${name} ${version} was already active`;
}

/** The answer of a check or an install, with the configurations that are not valid with it. */
export function AnswerSummary({ answer }: { answer: AdapterAnswer }) {
  const { name, version } = answer.adapter;
  const n = answer.summary.not_valid;
  const title = answerTitle(answer);
  let detail: string;
  if (answer.check) {
    detail = answer.previous_version
      ? `Nothing was installed. It would replace ${answer.previous_version} as the active version.`
      : `Nothing was installed. It would be the first version of ${name}.`;
    if (!answer.libraries_checked) detail += " The libraries were not checked.";
  } else if (answer.history_id) {
    detail = answer.previous_version
      ? `It replaced ${answer.previous_version}. Runs that start from now on use it; a run in progress keeps ${answer.previous_version}.`
      : `It is the first version of ${name}. Runs that start from now on use it.`;
  } else {
    detail = "Nothing changed.";
  }
  return (
    <div className="flex flex-col gap-3">
      <Notice
        icon={<StateIcon state="insync" className="mt-0.5 size-4 shrink-0 text-success" />}
        title={title}
      >
        <p className="text-pretty text-foreground-muted">{detail}</p>
      </Notice>
      {n > 0 && (
        <Notice
          tone="warning"
          title={`${n} of ${answer.summary.validated} configurations ${answer.check ? "would not be" : "are not"} valid with ${name} ${version}`}
        >
          <p className="text-pretty text-foreground-muted">
            {answer.check
              ? "Their runs would be refused until each configuration is changed."
              : "Their runs are refused until each configuration is changed, or until the previous version is active again."}
          </p>
          <ul className="mt-1 flex flex-col divide-y divide-warning-border/60">
            {answer.configurations_not_valid.map((c) => (
              <li key={c.config_id} className="flex flex-col gap-0.5 py-2 first:pt-1 last:pb-0">
                <Link
                  to="/configs/$configId"
                  params={{ configId: c.config_id }}
                  className="w-fit font-medium font-mono text-[13px] underline decoration-border-strong underline-offset-2 [overflow-wrap:anywhere] hover:decoration-foreground"
                >
                  {c.name ?? c.config_id}
                </Link>
                <p className="text-foreground-muted text-xs">{versionsText(c)}</p>
                {c.findings.map((f) => (
                  <p
                    key={`${f.registry_version}-${f.code}-${f.location}`}
                    className="font-mono text-subtle text-xs [overflow-wrap:anywhere]"
                  >
                    {f.code} at {f.location}
                  </p>
                ))}
              </li>
            ))}
          </ul>
        </Notice>
      )}
    </div>
  );
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
