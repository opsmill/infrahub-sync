/*
 * The answer of the last install or check on the Adapters page (FR-085). The Sync API answers in
 * the request, so the page shows the answer at once; nothing runs after it. After a check of an
 * adapter source, the install of the same tag and directory asks only for an optional reason.
 */
import { Button } from "@infrahub/ui";
import { useId, useState } from "react";

import { installFromAdapterSource, type SourceInstallRequest } from "#/api/actions";
import type { AdapterAnswer } from "#/api/types";
import { announce } from "#/components/announcer";

import { Actions, AdapterRefusal, AnswerSummary, answerTitle, ReasonInput } from "./parts";

/** An answer of the Sync API, with the request that it answers. */
export interface InstallOutcome {
  request: SourceInstallRequest;
  answer: AdapterAnswer;
}

/** The install that follows a check of an adapter source, with the tag and directory of the check. */
function InstallAfterCheck({
  outcome,
  onAnswer,
  onClose,
}: {
  outcome: InstallOutcome;
  onAnswer: (outcome: InstallOutcome) => void;
  onClose: () => void;
}) {
  const id = useId();
  const { answer } = outcome;
  // The install after a check starts with the reason that the check sent, which is optional.
  const [reason, setReason] = useState(outcome.request.reason);
  const [error, setError] = useState<unknown>();
  const [pending, setPending] = useState(false);

  async function install() {
    if (pending) return;
    setError(undefined);
    setPending(true);
    const request = { ...outcome.request, reason, check: false };
    const result = await installFromAdapterSource(request, crypto.randomUUID());
    setPending(false);
    if (result.kind === "answer") {
      onAnswer({ request, answer: result.answer });
    } else {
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
            setError(undefined);
          }}
        />
      </fieldset>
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
      <span className="sr-only" aria-live="polite">
        {pending ? "Sending the request" : ""}
      </span>
    </form>
  );
}

/** What the request was about, for the title of the answer. */
function titleOf({ request, answer }: InstallOutcome) {
  return (
    <>
      {answer.check ? "Check" : "Install"} from{" "}
      <span className="font-mono">{request.adapterSource}</span> at{" "}
      <span className="font-mono">{request.reference.trim()}</span>
      {request.directory.trim() && (
        <>
          {" "}
          in <span className="font-mono">{request.directory.trim()}</span>
        </>
      )}
    </>
  );
}

/** The answer above the list, until "Done" or "Close". */
export function AnswerPanel({
  outcome,
  canInstall,
  onAnswer,
  onClose,
}: {
  outcome: InstallOutcome;
  canInstall: boolean;
  onAnswer: (outcome: InstallOutcome) => void;
  onClose: () => void;
}) {
  const { answer } = outcome;
  return (
    <section
      aria-label="Install answer"
      className="flex flex-col gap-4 border-ring border-l-2 px-4 py-4"
    >
      <h2 className="font-semibold text-sm [overflow-wrap:anywhere]">{titleOf(outcome)}</h2>
      <AnswerSummary answer={answer} />
      {answer.check && canInstall ? (
        <InstallAfterCheck
          key={answer.adapter.version}
          outcome={outcome}
          onAnswer={(next) => {
            announce(`${answerTitle(next.answer)}.`);
            onAnswer(next);
          }}
          onClose={onClose}
        />
      ) : (
        <Actions>
          <Button
            variant={answer.check ? "ghost" : "primary"}
            size="sm"
            className="max-sm:h-11"
            onPress={onClose}
          >
            {answer.check ? "Close" : "Done"}
          </Button>
        </Actions>
      )}
    </section>
  );
}
