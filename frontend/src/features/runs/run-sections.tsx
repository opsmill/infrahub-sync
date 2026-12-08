import { Button, Card } from "@infrahub/ui";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";
import { cn } from "tailwind-variants";

import { fetchWithToken } from "#/api/client";
import { describeError } from "#/api/queries";
import type { Plan, Run } from "#/api/types";
import { DownloadIcon } from "#/components/icons";
import { CopyButton, FOCUS, Notice, SectionHeading } from "#/components/page";
import { BranchBadge, When } from "#/components/run-status";
import { PLAN_ARTIFACT_ID } from "#/domain/run-steps";
import type { System } from "#/domain/systems";
import { RunScheduleLine } from "#/features/schedules/ScheduleLine";
import { formatAbsolute, formatDuration } from "#/lib/time";

export { PLAN_ARTIFACT_ID };

/* ---------- changes ---------- */

export interface PlanRequest {
  data?: Plan;
  error: unknown;
  isPending: boolean;
  refetch: () => unknown;
}

/* ---------- files ---------- */

function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

const kindTitle = (kind: string) => {
  const words = kind.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

/** Saves a file from the browser; the link exists only for the click. */
function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  // Some browsers read the file after `click` returns, so the address stays valid for a while.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** A link cannot send the token, so the file is fetched with it and then saved. */
function ArtifactDownload({
  url,
  filename,
  title,
  size,
}: {
  url: string;
  filename: string;
  title: string;
  /** The size the Sync service recorded, in bytes, to show the progress. */
  size: number;
}) {
  const [pending, setPending] = useState(false);
  const [received, setReceived] = useState(0);
  const [error, setError] = useState<unknown>();

  async function download() {
    setPending(true);
    setReceived(0);
    setError(undefined);
    try {
      const response = await fetchWithToken(url);
      // The file is read in parts so the button shows how much has arrived.
      const chunks: BlobPart[] = [];
      const reader = response.body?.getReader();
      if (reader) {
        let total = 0;
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          chunks.push(value);
          total += value.byteLength;
          setReceived(total);
        }
      } else {
        chunks.push(await response.blob());
      }
      saveBlob(new Blob(chunks, { type: response.headers.get("Content-Type") ?? "" }), filename);
    } catch (caught) {
      setError(caught);
    } finally {
      setPending(false);
    }
  }

  const percent = size > 0 ? Math.min(100, Math.floor((received / size) * 100)) : undefined;

  const d = error === undefined ? undefined : describeError(error);
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        onPress={download}
        isDisabled={pending}
        aria-label={
          pending
            ? `Downloading ${title}${percent !== undefined ? `, ${percent}%` : ""}`
            : `Download ${title}`
        }
        className="text-foreground-muted pointer-coarse:h-11"
      >
        <DownloadIcon />
        {pending ? (
          <span className="tabular-nums">Downloading{percent !== undefined && ` ${percent}%`}</span>
        ) : (
          "Download"
        )}
      </Button>
      {d && (
        <Notice tone="danger" role="alert" title={d.title} className="basis-full">
          {d.detail && <p className="text-pretty text-foreground-muted">{d.detail}</p>}
          {d.codeLine && <p className="font-mono text-subtle text-xs">{d.codeLine}</p>}
        </Notice>
      )}
    </>
  );
}

/** Files the Sync service keeps for the run, from `run.artifact_refs`. */
export function RunFiles({ run }: { run: Run }) {
  const items = run.artifact_refs;
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="files" className="flex flex-col gap-3">
      <SectionHeading id="files" title="Files kept for this run" count={items.length} />
      <Card className="overflow-hidden">
        <ul className="divide-y">
          {items.map((a) => {
            const title = kindTitle(a.kind);
            const json = a.media_type === "application/json";
            return (
              <li
                key={a.artifact_id}
                className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 text-[13px]"
              >
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="font-medium">{title}</span>
                  <span className="text-subtle text-xs">
                    {json ? "JSON" : a.media_type} ·{" "}
                    <span className="tabular-nums">{formatBytes(a.size)}</span> ·{" "}
                    <When prefix="Saved " iso={a.created_at} />
                    {a.expires_at && (
                      <>
                        {" "}
                        · <When prefix="Expires " iso={a.expires_at} />
                      </>
                    )}
                  </span>
                  <span
                    className="flex min-w-0 items-center gap-1 font-mono text-subtle text-xs"
                    title={a.digest}
                  >
                    SHA-256 {a.digest.slice(0, 12)}…
                    <CopyButton value={a.digest} label="Copy SHA-256 digest" />
                  </span>
                </div>
                <ArtifactDownload
                  url={`/api/runs/${encodeURIComponent(run.run_id)}/artifacts/${encodeURIComponent(a.artifact_id)}`}
                  filename={`${run.run_id}-${a.artifact_id}${json ? ".json" : ""}`}
                  title={title}
                  size={a.size}
                />
              </li>
            );
          })}
        </ul>
      </Card>
    </section>
  );
}

/* ---------- details ---------- */

function SystemValue({ system }: { system: System }) {
  return (
    <>
      {system.label}
      {system.host && (
        <span className="font-mono text-subtle text-xs [overflow-wrap:anywhere]">
          {system.host}
        </span>
      )}
    </>
  );
}

/** Reference facts about the run that the header does not already show. */
export function Details({
  run,
  name,
  canReadConfig,
  source,
  destination,
}: {
  run: Run;
  name: string;
  canReadConfig: boolean;
  source?: System;
  destination?: System;
}) {
  const rows: [string, ReactNode][] = [
    [
      "Run ID",
      <>
        <span className="font-mono text-xs">{run.run_id}</span>
        <CopyButton value={run.run_id} label="Copy run ID" />
      </>,
    ],
    [
      "Configuration",
      <span className="[overflow-wrap:anywhere]">
        {canReadConfig && run.config_id ? (
          <Link
            to="/configs/$configId"
            params={{ configId: run.config_id }}
            search={{ version: run.registry_version ?? undefined }}
            className={cn(
              "relative rounded-sm text-accent before:absolute before:inset-x-0 before:-inset-y-3 before:content-[''] hover:underline",
              FOCUS
            )}
          >
            {name}
          </Link>
        ) : (
          name
        )}
        {run.registry_version != null && (
          <span className="whitespace-nowrap text-subtle"> · version {run.registry_version}</span>
        )}
      </span>,
    ],
  ];
  if (source) rows.push(["Source", <SystemValue system={source} />]);
  if (destination) rows.push(["Destination", <SystemValue system={destination} />]);
  if (run.destination_branch) {
    rows.push(["Destination branch", <BranchBadge branch={run.destination_branch} />]);
  }
  rows.push(["Started", formatAbsolute(run.started_at)]);
  // A scheduled run names its schedule, then the account it ran as: the schedule's owner when it
  // started. Older records name no account; the row then names only the schedule, or is left out.
  if (run.trigger_type === "scheduled") {
    rows.push([
      "Started by",
      <span className="flex min-w-0 flex-col">
        <RunScheduleLine run={run} />
        {run.actor && (
          <span className="text-subtle [overflow-wrap:anywhere]">Account: {run.actor}</span>
        )}
      </span>,
    ]);
  } else if (run.actor) {
    rows.push(["Started by", <span className="[overflow-wrap:anywhere]">{run.actor}</span>]);
  }
  if (run.approval) {
    rows.push([
      "Plan approved by",
      <span className="[overflow-wrap:anywhere]">{run.approval.approved_by}</span>,
    ]);
  }
  rows.push(["Finished", run.finished_at ? formatAbsolute(run.finished_at) : "Not finished"]);
  if (run.finished_at) {
    rows.push([
      "Duration",
      <span className="tabular-nums">{formatDuration(run.started_at, run.finished_at)}</span>,
    ]);
  }
  rows.push([
    "Package checksum",
    run.package_checksum ? (
      <span className="flex w-full min-w-0 items-center gap-1">
        <span className="min-w-0 truncate font-mono text-xs">{run.package_checksum}</span>
        <CopyButton value={run.package_checksum} label="Copy package checksum" />
      </span>
    ) : (
      "Not recorded"
    ),
  ]);
  return (
    <section aria-labelledby="details" className="flex flex-col gap-3">
      <SectionHeading id="details" title="Details" />
      <Card className="p-4">
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 text-[13px] sm:grid-cols-2 lg:grid-cols-3">
          {rows.map(([k, v]) => (
            <div key={k} className="flex min-w-0 flex-col gap-0.5">
              <dt className="text-subtle text-xs">{k}</dt>
              <dd className="flex min-h-6 min-w-0 flex-wrap items-center gap-1">{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
    </section>
  );
}
