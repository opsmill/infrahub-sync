import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import {
  useDeleteSchedule,
  useIdempotencyKey,
  usePauseSchedule,
  useResumeSchedule,
  useTakeOverSchedule,
} from "#/api/actions";
import { describeScheduleError, meQuery } from "#/api/queries";
import type { Schedule } from "#/api/types";
import { announce } from "#/components/announcer";
import { BranchBadge } from "#/components/run-status";
import { operationLabel } from "#/domain/schedules";
import {
  DialogFrame,
  finePointer,
  MutationError,
  ReasonField,
  resendHint,
} from "#/features/runs/form";

interface DialogProps {
  schedule: Schedule;
  onClose: () => void;
}

/** What a schedule action dialog needs from its mutation. */
interface ActionRequest {
  /** Sends the request with the retry key and the reason, and calls `onSuccess` on a 2xx answer. */
  send: (key: string, reason: string | null, onSuccess: () => void) => void;
  isPending: boolean;
  error: unknown;
  reset: () => void;
}

/**
 * A confirmation dialog for one schedule action, with an optional reason. The retry key stays the
 * same while the reason is unchanged, so pressing the button again after a lost answer resends the
 * same request (FR-021); a new reason is a new request.
 */
function ScheduleActionDialog({
  id,
  title,
  description,
  submitLabel,
  pendingLabel,
  done,
  danger = false,
  submitOnEnter = !danger,
  request,
  onClose,
}: {
  id: string;
  title: string;
  description: ReactNode;
  submitLabel: string;
  pendingLabel: string;
  /** Read to screen readers after a success. */
  done: string;
  danger?: boolean;
  /** Enter submits the dialog; off for a danger action and for a confirmation that must be read. */
  submitOnEnter?: boolean;
  request: ActionRequest;
  onClose: () => void;
}) {
  const [key, renew] = useIdempotencyKey();
  const [reason, setReason] = useState("");
  return (
    <DialogFrame
      isOpen
      onOpenChange={(open) => !open && onClose()}
      title={title}
      ariaLabel={title}
      description={description}
      error={
        request.error ? (
          <MutationError
            error={request.error}
            describe={describeScheduleError}
            retryHint={resendHint(submitLabel)}
          />
        ) : undefined
      }
      submitLabel={submitLabel}
      submitVariant={danger ? "danger" : "primary"}
      pendingLabel={pendingLabel}
      isPending={request.isPending}
      dismissLabel={danger ? "Keep schedule" : "Cancel"}
      autoFocusDismiss={danger}
      submitOnEnter={submitOnEnter}
      onSubmit={() =>
        request.send(key, reason.trim() || null, () => {
          onClose();
          announce(done);
        })
      }
    >
      <ReasonField
        id={id}
        value={reason}
        onChange={(v) => {
          setReason(v);
          renew();
          request.reset();
        }}
        autoFocus={!danger && finePointer()}
      />
    </DialogFrame>
  );
}

const path = (schedule: Schedule, key: string) => ({
  path: { schedule_id: schedule.schedule_id },
  header: { "Idempotency-Key": key },
});

export function PauseScheduleDialog({ schedule, onClose }: DialogProps) {
  const pause = usePauseSchedule();
  return (
    <ScheduleActionDialog
      id="pause-schedule-reason"
      title="Pause this schedule"
      description="The schedule starts no run until it is resumed."
      submitLabel="Pause schedule"
      pendingLabel="Pausing the schedule"
      done="Schedule paused"
      request={{
        send: (key, reason, onSuccess) =>
          pause.mutate({ params: path(schedule, key), body: { reason } }, { onSuccess }),
        isPending: pause.isPending,
        error: pause.error,
        reset: pause.reset,
      }}
      onClose={onClose}
    />
  );
}

/**
 * "Its next starts run under your account, alice." A resume and a take-over both make the acting
 * account responsible for the schedule's next starts (`resume` and `take_over` in
 * infrahub_sync/service/schedules.py). A start whose owner is disabled or deleted stops the
 * schedule with `owner-not-found`.
 */
function NextStartsUnder() {
  const me = useQuery(meQuery()).data;
  return (
    <p>
      Its next starts run under your account
      {me && (
        <>
          , <span className="font-medium text-foreground">{me.actor}</span>
        </>
      )}
      . If your account is disabled or deleted, the schedule stops at its next start.
    </p>
  );
}

export function ResumeScheduleDialog({ schedule, onClose }: DialogProps) {
  const resume = useResumeSchedule();
  return (
    <ScheduleActionDialog
      id="resume-schedule-reason"
      title="Resume this schedule"
      description={
        <>
          <p>The schedule starts runs again from its next start.</p>
          <NextStartsUnder />
        </>
      }
      submitLabel="Resume schedule"
      pendingLabel="Resuming the schedule"
      done="Schedule resumed"
      request={{
        send: (key, reason, onSuccess) =>
          resume.mutate({ params: path(schedule, key), body: { reason } }, { onSuccess }),
        isPending: resume.isPending,
        error: resume.error,
        reset: resume.reset,
      }}
      onClose={onClose}
    />
  );
}

export function DeleteScheduleDialog({ schedule, onClose }: DialogProps) {
  const remove = useDeleteSchedule();
  const branch = schedule.open_branch?.branch;
  return (
    <ScheduleActionDialog
      id="delete-schedule-reason"
      title="Delete this schedule"
      description={
        <>
          <p>
            A run in progress is not cancelled. An open review branch and its proposed change stay
            in Infrahub.
          </p>
          {branch && (
            <p className="mt-1">
              Open review branch: <BranchBadge branch={branch} />
            </p>
          )}
        </>
      }
      submitLabel="Delete schedule"
      pendingLabel="Deleting the schedule"
      done="Schedule deleted"
      danger
      request={{
        send: (key, reason, onSuccess) =>
          remove.mutate({ params: path(schedule, key), body: { reason } }, { onSuccess }),
        isPending: remove.isPending,
        error: remove.error,
        reset: remove.reset,
      }}
      onClose={onClose}
    />
  );
}

/**
 * Take over a schedule (FR-014, FR-016). The answer is the schedule after the take-over, which
 * the page shows. A schedule stopped with `owner-not-found` becomes active, unless it writes to the
 * default branch while the Sync API requires approval: it then stays stopped with
 * `approval-required` (`take_over` in infrahub_sync/service/schedules.py), and the dialog says so
 * before the take-over. The page offers the dialog only to an account that may manage schedules of
 * this operation.
 */
export function TakeOverScheduleDialog({ schedule, onClose }: DialogProps) {
  const takeOver = useTakeOverSchedule();
  const me = useQuery(meQuery()).data;
  const staysStoppedForApproval =
    schedule.state === "stopped" &&
    schedule.state_reason === "owner-not-found" &&
    schedule.write_target === "default-branch" &&
    me?.approval_required === true;
  return (
    <ScheduleActionDialog
      id="take-over-schedule-reason"
      title="Take over this schedule"
      description={
        <>
          <p>
            Owner now: <span className="font-medium text-foreground">{schedule.owner}</span>. Each
            run: {operationLabel(schedule.operation)}.
          </p>
          <p>
            You become the owner of this schedule. Its next runs record you as the account that
            started them.
          </p>
          {schedule.state === "paused" && (
            <p>The schedule stays paused. Resume it to start runs again.</p>
          )}
          {schedule.state === "stopped" && schedule.state_reason !== "owner-not-found" && (
            <p>The schedule stays stopped. Resume it when the reason it stopped no longer holds.</p>
          )}
          {staysStoppedForApproval && (
            <p>
              The schedule stays stopped: it writes to the default branch, and this Sync API
              requires an approved plan before every write to the default branch. Change the write
              target to branch review to start runs again.
            </p>
          )}
          <NextStartsUnder />
        </>
      }
      submitLabel="Take over schedule"
      pendingLabel="Taking over the schedule"
      done="You own this schedule"
      submitOnEnter={false}
      request={{
        send: (key, reason, onSuccess) =>
          takeOver.mutate({ params: path(schedule, key), body: { reason } }, { onSuccess }),
        isPending: takeOver.isPending,
        error: takeOver.error,
        reset: takeOver.reset,
      }}
      onClose={onClose}
    />
  );
}
