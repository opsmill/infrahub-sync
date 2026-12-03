/*
 * The build job that the Adapters page follows (FR-088). It is drawn from
 * `GET /adapter-builds/{build_job_id}` alone, so a reload or another side entry shows the same
 * timeline and result; only the reason of the install that follows a check is typed again.
 */
import { Button } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";

import { installFromAdapterSource, useInvalidateAdapters } from "#/api/actions";
import { isEnvelope } from "#/api/errors";
import { adapterBuildQuery, buildEnded } from "#/api/queries";
import type { AdapterAnswer, BuildJob } from "#/api/types";
import { announce } from "#/components/announcer";
import { Bar, ErrorPanel } from "#/components/page";
import { FormProblem } from "#/features/accounts/shared";

import {
  Actions,
  AdapterRefusal,
  AnswerSummary,
  BuildTimeline,
  JobFailure,
  ReasonInput,
  stageText,
} from "./parts";

/** What the job is about, for its title. */
function titleOf(job: BuildJob) {
  const what = job.check ? "Check" : "Install";
  const s = job.source;
  if (s.kind === "adapter-source") {
    return (
      <>
        {what} from <span className="font-mono">{s.adapter_source}</span> at{" "}
        <span className="font-mono">{s.reference}</span>
        {s.directory && (
          <>
            {" "}
            in <span className="font-mono">{s.directory}</span>
          </>
        )}
      </>
    );
  }
  return `${what} from a source archive`;
}

/** The install that follows a check of an adapter source, with the tag and directory of the job. */
function InstallAfterCheck({
  job,
  answer,
  onStarted,
  onClose,
}: {
  job: BuildJob;
  answer: AdapterAnswer;
  onStarted: (job: BuildJob) => void;
  onClose: () => void;
}) {
  const id = useId();
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string>();
  const [error, setError] = useState<unknown>();
  const [pending, setPending] = useState(false);

  async function install() {
    if (pending) return;
    if (!reason.trim()) {
      setProblem("Type the reason for this install.");
      document.getElementById(`${id}-reason`)?.focus();
      return;
    }
    setProblem(undefined);
    setError(undefined);
    setPending(true);
    const result = await installFromAdapterSource(
      {
        adapterSource: job.source.adapter_source ?? "",
        reference: job.source.reference ?? "",
        directory: job.source.directory ?? "",
        reason,
        check: false,
      },
      crypto.randomUUID()
    );
    setPending(false);
    if (result.kind === "job") {
      announce(
        `The build of ${answer.adapter.name} ${answer.adapter.version} is waiting for a worker.`
      );
      onStarted(result.job);
    } else if (result.kind === "refused") {
      setError(result.error);
    }
  }

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void install();
      }}
    >
      <fieldset disabled={pending} className="m-0 min-w-0 border-0 p-0">
        <ReasonInput
          id={`${id}-reason`}
          value={reason}
          onChange={(v) => {
            setReason(v);
            setProblem(undefined);
            setError(undefined);
          }}
          invalid={Boolean(problem)}
        />
      </fieldset>
      {problem && <FormProblem id={`${id}-problem`}>{problem}</FormProblem>}
      {error !== undefined && <AdapterRefusal error={error} adapter={answer.adapter} />}
      <Actions>
        <Button
          variant="ghost"
          size="sm"
          className="max-sm:h-11"
          isDisabled={pending}
          onPress={onClose}
        >
          Close
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="sm"
          className="max-sm:h-11"
          isPending={pending}
        >
          {`Install ${answer.adapter.name} ${answer.adapter.version}${answer.summary.not_valid > 0 ? " anyway" : ""}`}
        </Button>
      </Actions>
    </form>
  );
}

/**
 * One build job, above the list in every side entry, until "Done" or "Close". While it runs it has
 * no close button: the job goes on in the worker whatever the page does.
 */
export function BuildPanel({
  buildJobId,
  canBuild,
  canChangeTag,
  onClose,
  onStarted,
  onChangeTag,
}: {
  buildJobId: string;
  canBuild: boolean;
  /** True when the adapter source of a failed job is saved, so its install form can open. */
  canChangeTag: (job: BuildJob) => boolean;
  onClose: () => void;
  onStarted: (job: BuildJob) => void;
  onChangeTag: (job: BuildJob) => void;
}) {
  const build = useQuery(adapterBuildQuery(buildJobId));
  const invalidate = useRef(useInvalidateAdapters());
  const job = build.data;
  const ended = buildEnded(job);
  const announced = useRef<string>(undefined);

  useEffect(() => {
    if (!job) return;
    const text = stageText(job);
    if (announced.current !== undefined && announced.current !== text) announce(text);
    announced.current = text;
  }, [job]);

  // The list shows the new active version once the install that followed the build ended.
  useEffect(() => {
    if (ended) void invalidate.current();
  }, [ended]);

  let body: ReactNode;
  if (!job) {
    body = build.isError ? (
      <ErrorPanel
        compact
        error={build.error}
        onRetry={() => void build.refetch()}
        // A job that cannot be read must not hold the page: Close removes it from the address.
        action={
          <Button variant="ghost" size="sm" onPress={onClose}>
            Close
          </Button>
        }
      />
    ) : (
      <div aria-busy="true">
        <span className="sr-only">Loading the build job</span>
        <Bar className="h-24 w-full" />
      </div>
    );
  } else {
    const install = job.install;
    const refusal = install && isEnvelope(install) ? install : undefined;
    const answer = install && !refusal ? (install as unknown as AdapterAnswer) : undefined;
    const followUp =
      canBuild && answer?.check && job.state === "built" && job.source.kind === "adapter-source";
    body = (
      <>
        <BuildTimeline job={job} />
        <JobFailure job={job} />
        {refusal && <AdapterRefusal error={refusal} adapter={job.adapter} />}
        {answer && <AnswerSummary answer={answer} />}
        {followUp && answer ? (
          <InstallAfterCheck job={job} answer={answer} onStarted={onStarted} onClose={onClose} />
        ) : (
          ended && (
            <Actions>
              {job.state === "failed" && canBuild && canChangeTag(job) && (
                <Button
                  variant="outline"
                  size="sm"
                  className="max-sm:h-11"
                  onPress={() => onChangeTag(job)}
                >
                  Change the tag
                </Button>
              )}
              <Button
                variant={answer && !answer.check ? "primary" : "ghost"}
                size="sm"
                className="max-sm:h-11"
                onPress={onClose}
              >
                {answer && !answer.check ? "Done" : "Close"}
              </Button>
            </Actions>
          )
        )}
      </>
    );
  }

  return (
    <section
      aria-label="Build job"
      className="flex flex-col gap-4 border-ring border-l-2 px-4 py-4"
    >
      <h2 className="font-semibold text-sm [overflow-wrap:anywhere]">
        {job ? titleOf(job) : "Build job"}
      </h2>
      {body}
    </section>
  );
}
