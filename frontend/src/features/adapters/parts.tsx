/*
 * The parts of the Adapters page that its forms share: the frame of a form in the list, the reason,
 * the answers and refusals of the Sync API, and the timeline of a build job.
 */
import { Link } from "@tanstack/react-router";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from "react";
import { cn } from "tailwind-variants";

import { describeAdapterError } from "#/api/queries";
import type { AdapterAnswer, BuildJob } from "#/api/types";
import { CODE_CHIP } from "#/components/classes";
import { StateIcon } from "#/components/icons";
import { Notice } from "#/components/page";
import { Field, INPUT } from "#/features/runs/form";
import { formatDuration, useNow } from "#/lib/time";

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
      hint="Required for an install. Kept in the history of the adapter and in the audit log, for example the issue the version fixes."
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

/** The explicit option of a prebuilt file under a reserved name, with what it means (FR-089). */
export function ReservedNameConsent({
  name,
  checked,
  disabled,
  onChange,
}: {
  name: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <label
      htmlFor={id}
      className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-warning-border bg-warning-surface px-3 py-2.5 text-sm pointer-coarse:min-h-11 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring"
    >
      <input
        id={id}
        type="checkbox"
        className="mt-0.5 size-4 shrink-0 accent-accent outline-none"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="flex flex-col gap-0.5">
        <span className="font-medium">
          Install <span className="font-mono">{name}</span> from this file under its reserved name
        </span>
        <span className="text-pretty text-foreground-muted text-xs">
          Sync cannot tell where the file comes from. Choose this only for a file you took from an
          OpsMill adapter release. The history of the adapter records the choice.
        </span>
      </span>
    </label>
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

/** The answer of a check or an install, with the configurations that are not valid with it. */
export function AnswerSummary({ answer }: { answer: AdapterAnswer }) {
  const { name, version } = answer.adapter;
  const n = answer.summary.not_valid;
  const title = answer.check
    ? `Check passed: ${name} ${version} can be installed`
    : answer.history_id
      ? `${name} ${version} is active`
      : `${name} ${version} was already active`;
  let detail: string;
  if (answer.check) {
    detail = answer.previous_version
      ? `Nothing was installed. It would replace ${answer.previous_version} as the active version.`
      : `Nothing was installed. It would be the first version of ${name}.`;
    if (!answer.libraries_checked)
      detail += " The libraries are checked when a worker builds the file.";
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
        {/* An install of the version that is active already records nothing (`history_id` null). */}
        {answer.reserved_name_override && (answer.check || answer.history_id) && (
          <p className="text-foreground-muted text-xs">
            {answer.check
              ? `It would be installed under the reserved name ${name}, and the history would record it.`
              : `Installed under the reserved name ${name}. The history records it.`}
          </p>
        )}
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

const STAGES = ["Waiting for a worker", "Building", "Installing"] as const;

/**
 * The stage a job is in, or the stage it failed in: a failed job that no worker took has no
 * `started_at` and failed while waiting; any other failed job failed while building. A refused
 * install ends the job `built`, never `failed`.
 */
const stageIndex = (job: BuildJob): number => {
  if (job.state === "waiting") return 0;
  if (job.state === "building") return 1;
  if (job.state === "failed") return job.started_at ? 1 : 0;
  return 2;
};

/** The label of a stage; a check reads the project and checks the configurations instead. */
function stageLabel(job: BuildJob, i: number): string {
  if (job.check && i === 1) return "Reading the project";
  if (job.check && i === 2) return "Checking the configurations";
  return STAGES[i];
}

/** What the page announces for the stage a job is in. */
export function stageText(job: BuildJob): string {
  if (job.state === "failed") return "The build failed.";
  if (job.state === "built") return job.check ? "The check ended." : "The build ended.";
  return `${stageLabel(job, stageIndex(job))}.`;
}

const timeOf = (iso: string) => new Date(iso).toLocaleTimeString("en-GB");

/**
 * The stages of a build job as a timeline, with the times the Sync API records: the request, the
 * start of the build, and the end of the job. The install stage has no start of its own, so it shows
 * when the job ended.
 */
export function BuildTimeline({ job }: { job: BuildJob }) {
  const now = useNow(1000);
  const index = stageIndex(job);
  const ended = job.state === "built" || job.state === "failed";
  const times = [job.requested_at, job.started_at, null];
  return (
    <div className="flex flex-col gap-2">
      <ol className="flex flex-col" aria-label="Build job">
        {STAGES.map((_, i) => {
          const state =
            job.state === "failed" && i === index
              ? "failed"
              : i < index || (ended && i === index)
                ? "done"
                : i === index
                  ? "active"
                  : "idle";
          const label = state === "failed" ? "Build failed" : stageLabel(job, i);
          const start = times[i];
          return (
            <li key={label} className="relative flex gap-3 pb-4 last:pb-0">
              {i < STAGES.length - 1 && (
                <span
                  aria-hidden="true"
                  className={cn(
                    "absolute top-5 bottom-0 left-[7px] w-px",
                    state === "done" ? "bg-success-strong/50" : "bg-border"
                  )}
                />
              )}
              <StateIcon
                state={
                  state === "done"
                    ? "insync"
                    : state === "failed"
                      ? "failed"
                      : state === "active"
                        ? "running"
                        : "idle"
                }
                className={cn(
                  "relative mt-0.5 size-4 shrink-0 bg-content",
                  state === "done"
                    ? "text-success"
                    : state === "failed"
                      ? "text-danger"
                      : state === "active"
                        ? "text-accent"
                        : "text-subtle-muted"
                )}
              />
              <div className="flex min-w-0 flex-col gap-0.5 text-sm">
                <span className={cn("font-medium", state === "idle" && "text-subtle")}>
                  {label}
                </span>
                <span className="text-subtle text-xs tabular-nums">
                  {state === "idle"
                    ? "not started"
                    : state === "active"
                      ? `${formatDuration(start ?? job.requested_at, now)} so far`
                      : start
                        ? `started ${timeOf(start)}`
                        : i === STAGES.length - 1 && job.ended_at
                          ? `ended ${timeOf(job.ended_at)}`
                          : ""}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-foreground-muted">
        {job.adapter && (
          <span>
            <span className="font-mono">{job.adapter.name}</span>{" "}
            <span className="font-mono tabular-nums">{job.adapter.version}</span>
          </span>
        )}
        <code className={cn(CODE_CHIP, "text-[11px]")}>job {job.build_job_id}</code>
      </p>
      <span className="sr-only" aria-live="polite">
        {stageText(job)}
      </span>
    </div>
  );
}

export function JobFailure({ job }: { job: BuildJob }) {
  if (job.state !== "failed") return null;
  return (
    <Notice tone="danger" role="alert" title="The worker could not build the adapter">
      {job.message && <p className="text-pretty text-foreground-muted">{job.message}</p>}
      {job.cause && <p className="font-mono text-subtle text-xs">{job.cause}</p>}
    </Notice>
  );
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
