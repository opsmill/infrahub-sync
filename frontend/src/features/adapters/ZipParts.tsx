/*
 * A .zip on the Adapters page: the drop area, which reads each .zip before any request, and the
 * review, which checks it at once and installs it (FR-086, FR-089).
 */
import { Button } from "@infrahub/ui";
import { type DragEvent, useEffect, useId, useRef, useState } from "react";
import { cn } from "tailwind-variants";

import { type InstallResult, installAdapterZip, useInvalidateAdapters } from "#/api/actions";
import type { Adapter, BuildJob } from "#/api/types";
import { announce } from "#/components/announcer";
import { CODE_CHIP, FOCUS_RAC } from "#/components/classes";
import { isZipProblem, readAdapterZip, type ZipReading } from "#/domain/adapter-zip";
import { CHECK_REASON, reservedNameOption } from "#/domain/adapters";
import { FormProblem } from "#/features/accounts/shared";

import {
  Actions,
  AdapterRefusal,
  AnswerSummary,
  formatBytes,
  InListFrame,
  Pending,
  ReasonInput,
  ReservedNameConsent,
} from "./parts";

/** A .zip the page read and can send: its name and size, its bytes, and what it holds. */
export interface Dropped {
  file: { name: string; size: number };
  bytes: Uint8Array;
  reading: ZipReading;
}

const KIND_WORDS: Record<ZipReading["kind"], { title: string; detail: string }> = {
  file: { title: "Prebuilt file", detail: "Sync installs it as it is." },
  archive: {
    title: "Source archive",
    detail: "A worker builds it, then Sync installs the result.",
  },
};

/** Reads the .zip the person chose or dropped; a problem is shown under the drop area. */
function useZipReader(onRead: (dropped: Dropped) => void, sourceBuilds: boolean) {
  const [problem, setProblem] = useState<string>();
  const [reading, setReading] = useState(false);
  async function read(files: FileList | null | undefined) {
    if (!files || files.length === 0) return;
    if (files.length > 1) {
      setProblem("Drop one file at a time.");
      return;
    }
    const file = files[0];
    setReading(true);
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const result = await readAdapterZip(bytes);
      if (isZipProblem(result)) {
        setProblem(`${file.name}: ${result.problem}`);
        announce(`${file.name} is refused.`);
      } else if (result.kind === "archive" && !sourceBuilds) {
        setProblem("Building from source is turned off on this deployment.");
        announce(`${file.name} is refused.`);
      } else {
        setProblem(undefined);
        onRead({ file: { name: file.name, size: file.size }, bytes, reading: result });
      }
    } catch {
      setProblem(`${file.name} cannot be read.`);
    } finally {
      setReading(false);
    }
  }
  return { problem, reading, read };
}

/** The drop area of a .zip, with a button that opens the file chooser. */
export function ZipDrop({
  onDropped,
  label,
  compact = false,
  sourceBuilds = true,
}: {
  onDropped: (dropped: Dropped) => void;
  label?: string;
  compact?: boolean;
  sourceBuilds?: boolean;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const zip = useZipReader(onDropped, sourceBuilds);
  const onDragOver = (e: DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    setOver(true);
  };
  return (
    <div className="flex flex-col gap-2">
      <section
        aria-label="Install from a .zip"
        aria-busy={zip.reading}
        aria-describedby={zip.problem ? `${id}-problem` : undefined}
        onDragEnter={onDragOver}
        onDragOver={onDragOver}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void zip.read(e.dataTransfer.files);
        }}
        className={cn(
          "flex flex-wrap items-center justify-center gap-x-2 gap-y-1 rounded-xl border border-border-strong border-dashed text-center text-[13px] text-foreground-muted transition-colors duration-150 ease-out motion-reduce:transition-none",
          compact ? "px-3 py-3" : "px-4 py-5",
          over && "border-ring bg-content-muted"
        )}
      >
        <span>
          {label ??
            (sourceBuilds
              ? "Drop a prebuilt file or a source archive here, or"
              : "Drop a prebuilt file here, or")}
        </span>
        <Button
          variant="outline"
          size="xs"
          className={cn(FOCUS_RAC, "pointer-coarse:min-h-11")}
          isDisabled={zip.reading}
          onPress={() => input.current?.click()}
        >
          choose a file
        </Button>
        <input
          ref={input}
          type="file"
          accept=".zip,application/zip"
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          data-testid="zip-input"
          onChange={(e) => {
            void zip.read(e.target.files);
            e.target.value = "";
          }}
        />
        <p className="basis-full text-subtle text-xs">
          {sourceBuilds
            ? "The page reads the .zip: a source archive is built by a worker, a prebuilt file is installed as it is."
            : "The page reads the .zip and installs a prebuilt file as it is."}
        </p>
      </section>
      {zip.problem && <FormProblem id={`${id}-problem`}>{zip.problem}</FormProblem>}
    </div>
  );
}

/**
 * The review of a .zip the page read: what it is, the check that starts at once, then the install.
 * A prebuilt file under a name of the list of the image is refused first; the explicit option sends
 * the check again with `allow_reserved_name`. A source archive answers a build job, which the page
 * follows in place of the review.
 */
export function ZipReview({
  dropped,
  adapters,
  onClose,
  onJob,
}: {
  dropped: Dropped;
  adapters: readonly Adapter[];
  onClose: () => void;
  onJob: (job: BuildJob) => void;
}) {
  const id = useId();
  const invalidate = useInvalidateAdapters();
  const { reading, file, bytes } = dropped;
  const [reason, setReason] = useState("");
  const [allowReserved, setAllowReserved] = useState(false);
  const [pending, setPending] = useState(false);
  const [checking, setChecking] = useState(true);
  const [result, setResult] = useState<InstallResult>();
  const [problem, setProblem] = useState<string>();
  const started = useRef(false);
  const previous = adapters.find((a) => a.name === reading.name)?.active?.version ?? null;
  const declared = { name: reading.name, version: reading.version };

  async function send(check: boolean, allow: boolean) {
    setPending(true);
    setChecking(check);
    setResult(undefined);
    // Each request is a new intent: a check, the check with the option, the install.
    const next = await installAdapterZip(
      reading.kind,
      bytes,
      {
        reason: check ? reason.trim() || CHECK_REASON : reason.trim(),
        check,
        allowReservedName: reading.kind === "file" && allow,
      },
      crypto.randomUUID()
    );
    setPending(false);
    if (next.kind === "job") {
      announce(`The build of ${reading.name} ${reading.version} is waiting for a worker.`);
      onJob(next.job);
      return;
    }
    setResult(next);
    if (next.kind === "answer") {
      if (!next.answer.check) void invalidate();
      announce(
        next.answer.check
          ? `Check passed for ${reading.name} ${reading.version}.`
          : `${reading.name} ${reading.version} is active.`
      );
    } else {
      announce(`The Sync API refused ${reading.name} ${reading.version}.`);
    }
  }

  // The check starts as soon as the .zip is read: it builds nothing for either kind.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void send(true, false);
  });

  const answer = result?.kind === "answer" ? result.answer : undefined;
  const refusal = result?.kind === "refused" ? result.error : undefined;
  const reservedName =
    refusal !== undefined && reading.kind === "file" ? reservedNameOption(refusal) : undefined;
  const checkAnswer = answer?.check ? answer : undefined;
  const installed = answer !== undefined && !answer.check;
  const words = KIND_WORDS[reading.kind];

  return (
    <InListFrame
      title={
        <>
          Install <span className="font-mono">{reading.name}</span>{" "}
          <span className="font-mono tabular-nums">{reading.version}</span>
        </>
      }
      onEscape={pending ? undefined : onClose}
    >
      <dl className="-mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-[13px]">
        <dt className="text-subtle">File</dt>
        <dd className="min-w-0 [overflow-wrap:anywhere]">
          <span className="font-mono">{file.name}</span>{" "}
          <span className="text-subtle tabular-nums">
            {formatBytes(file.size)} · {reading.members} members
          </span>
        </dd>
        <dt className="text-subtle">Kind</dt>
        <dd className="min-w-0">
          <span className="font-medium">{words.title}</span>: {words.detail}{" "}
          <span className="text-subtle">
            Found{" "}
            {reading.evidence.map((e, i) => (
              <span key={e}>
                {i > 0 && ", "}
                <code className={CODE_CHIP}>{e}</code>
              </span>
            ))}
            .
          </span>
        </dd>
        <dt className="text-subtle">Active</dt>
        <dd className="min-w-0">
          {previous ? (
            <>
              <span className="font-mono tabular-nums">{previous}</span>, replaced by this version
            </>
          ) : (
            "none: this is the first version of the adapter"
          )}
        </dd>
      </dl>

      {pending && (
        <Pending>
          {checking ? "Checking every configuration that names the adapter" : "Installing"}
        </Pending>
      )}
      {refusal !== undefined && <AdapterRefusal error={refusal} adapter={declared} />}
      {reservedName && (
        <ReservedNameConsent
          name={reservedName}
          checked={allowReserved}
          disabled={pending}
          onChange={(next) => {
            setAllowReserved(next);
            if (next) void send(true, true);
          }}
        />
      )}
      {answer && <AnswerSummary answer={answer} />}

      {checkAnswer && !pending && (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!reason.trim()) {
              setProblem("Type the reason for this install.");
              document.getElementById(`${id}-reason`)?.focus();
              return;
            }
            setProblem(undefined);
            void send(false, allowReserved);
          }}
        >
          <ReasonInput
            id={`${id}-reason`}
            value={reason}
            onChange={(v) => {
              setReason(v);
              setProblem(undefined);
            }}
            invalid={Boolean(problem)}
          />
          {problem && <FormProblem id={`${id}-problem`}>{problem}</FormProblem>}
          <Actions>
            <Button variant="ghost" size="sm" className="max-sm:h-11" onPress={onClose}>
              Discard
            </Button>
            <Button type="submit" variant="primary" size="sm" className="max-sm:h-11">
              {`Install ${checkAnswer.adapter.name} ${checkAnswer.adapter.version}${checkAnswer.summary.not_valid > 0 ? " anyway" : ""}`}
            </Button>
          </Actions>
        </form>
      )}
      {!pending && !checkAnswer && result && (
        <Actions>
          <Button
            size="sm"
            variant={installed ? "primary" : "outline"}
            className="max-sm:h-11"
            onPress={onClose}
          >
            {installed ? "Done" : "Discard"}
          </Button>
        </Actions>
      )}
    </InListFrame>
  );
}
