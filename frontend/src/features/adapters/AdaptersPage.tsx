/*
 * The Adapters page, "Sources on the side" (spec 031, decision of 2026-12-01,
 * contracts/web-interface.md). A side column lists where adapters come from; choosing an entry
 * filters the list and shows what the entry is. An Adapter Manager installs and updates adapter
 * versions here; an administrator also adds adapter sources. Every other account views the list.
 */
import { Button, Card } from "@infrahub/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { type ReactNode, useRef, useState } from "react";
import { cn } from "tailwind-variants";

import { useInvalidateAdapters } from "#/api/actions";
import { adapterSourcesQuery, adaptersQuery, hasPermission, meQuery } from "#/api/queries";
import type { Adapter, AdapterSource } from "#/api/types";
import { FOCUS_RAC } from "#/components/classes";
import { Bar, ErrorPanel, Notice, PageMessage } from "#/components/page";
import { originOf, type SideSource, sideSources } from "#/domain/adapters";
import { formatRelative, useNow } from "#/lib/time";
import { useDocumentTitle } from "#/lib/title";

import { AnswerPanel, type InstallOutcome } from "./AnswerPanel";
import { InListFrame } from "./parts";
import { AddSourceForm, type InstallPreset, SourceInstall } from "./SourceForms";
import { keyOf, type Selected, searchOf, selectedOf } from "./search";
import { UpdatePanel } from "./UpdatePanel";

/** What is open in the list of the selected entry. */
type Open = { type: "install"; preset?: InstallPreset } | { type: "update"; name: string };

const originKey = (adapter: Adapter): string => {
  const origin = originOf(adapter);
  return origin.kind === "source" ? `source:${origin.name}` : origin.kind;
};

function SideItem({
  label,
  detail,
  count,
  current,
  onPress,
  entry,
  mono = false,
  add = false,
}: {
  label: string;
  detail?: string;
  count?: number;
  current: boolean;
  onPress: () => void;
  entry: string;
  mono?: boolean;
  add?: boolean;
}) {
  return (
    <li className="max-md:shrink-0">
      <button
        type="button"
        onClick={onPress}
        aria-current={current ? "true" : undefined}
        data-side-entry={entry}
        className={cn(
          "flex w-full min-w-0 items-start gap-2 rounded-lg px-2.5 py-2 text-left text-sm transition-colors duration-150 ease-out motion-reduce:transition-none max-md:items-center pointer-coarse:min-h-11",
          "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
          current
            ? "bg-content text-foreground shadow-[0_0_0_1px_var(--color-border)]"
            : "text-foreground-muted hover:bg-highlight hover:text-foreground",
          add && "text-accent"
        )}
      >
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span
            className={cn(
              "[overflow-wrap:anywhere]",
              mono && "font-mono text-[13px]",
              current && "font-medium"
            )}
          >
            {add && (
              <span aria-hidden="true" className="mr-1">
                +
              </span>
            )}
            {label}
          </span>
          {detail && <span className="text-subtle text-xs max-md:hidden">{detail}</span>}
        </span>
        {count !== undefined && <span className="text-subtle text-xs tabular-nums">{count}</span>}
      </button>
    </li>
  );
}

/** Where the active version of a row comes from, in words. */
function sourceLine(adapter: Adapter): ReactNode {
  const a = adapter.active;
  const s = a?.source;
  if (!a || !s) return "no active version";
  if (s.kind === "adapter-source")
    return (
      <>
        tag <span className="font-mono">{s.reference}</span>
        {s.directory && (
          <>
            {" "}
            in <span className="font-mono">{s.directory}</span>
          </>
        )}
      </>
    );
  return null;
}

function AdapterRow({
  adapter,
  now,
  showOrigin,
  action,
  children,
}: {
  adapter: Adapter;
  now: number;
  showOrigin: boolean;
  action?: ReactNode;
  children?: ReactNode;
}) {
  const a = adapter.active;
  // The install of a listed version that a start could not make, with its cause (FR-097, T257).
  const pending = adapter.pending_install;
  const origin = originOf(adapter);
  return (
    <li className={cn(children && "bg-content-muted/50")}>
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-1 px-4 py-3 text-sm">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="font-medium font-mono text-[13px] [overflow-wrap:anywhere]">
            {adapter.name}
          </span>
          <p className="text-[13px] text-foreground-muted [overflow-wrap:anywhere]">
            {a && (
              <>
                <span className="font-mono tabular-nums">{a.version}</span> ·{" "}
              </>
            )}
            {showOrigin && origin.kind === "source" && (
              <>
                <span className="font-mono">{origin.name}</span>,{" "}
              </>
            )}
            {sourceLine(adapter)}
          </p>
          <p className="text-subtle text-xs">
            {a?.activated_at && (
              <>
                activated{" "}
                <time dateTime={a.activated_at} title={a.activated_at}>
                  {formatRelative(a.activated_at, now)}
                </time>
                {a.activated_by && (
                  <>
                    {" "}
                    by <span className="[overflow-wrap:anywhere]">{a.activated_by}</span>
                  </>
                )}{" "}
                ·{" "}
              </>
            )}
            <span className="tabular-nums">{adapter.configurations}</span>{" "}
            {adapter.configurations === 1 ? "configuration" : "configurations"}
            {a && (
              <>
                {" "}
                · ready on <span className="tabular-nums">{a.ready_workers}</span>{" "}
                {a.ready_workers === 1 ? "sync worker" : "sync workers"}
              </>
            )}
            {pending && (
              <>
                {" "}
                · pending {pending.kind === "migration" ? "migration to" : "install of"}{" "}
                <span className="font-mono tabular-nums">{pending.version}</span>:{" "}
                <span className="font-mono">{pending.cause}</span>
              </>
            )}
          </p>
        </div>
        {action}
      </div>
      {children}
    </li>
  );
}

function SourceFacts({
  source,
  count,
  canManageSources,
}: {
  source: SideSource;
  count: number;
  canManageSources: boolean;
}) {
  const access =
    source.tokenSet === null
      ? "Git repository"
      : source.tokenSet
        ? "token set"
        : "public, no token";
  return (
    <p className="text-subtle text-xs [overflow-wrap:anywhere]">
      {source.address && (
        <>
          <span className="font-mono">{source.address}</span> ·{" "}
        </>
      )}
      {access} · <span className="tabular-nums">{count}</span>{" "}
      {count === 1 ? "adapter" : "adapters"}
      {canManageSources &&
        !source.saved &&
        source.tokenSet === null &&
        " · not saved as an adapter source"}
    </p>
  );
}

const ALL_HEADING = {
  title: "All adapters",
  text: "Choose an adapter source on the side to install from it.",
};

/** The Adapters page. */
export function AdaptersPage() {
  useDocumentTitle("Adapters");
  const search = useSearch({ from: "/adapters" });
  const navigate = useNavigate();
  const client = useQueryClient();
  const now = useNow();
  const me = useQuery(meQuery());
  const canInstall = hasPermission(me.data, "manage-adapters");
  const canManageSources = hasPermission(me.data, "manage-adapter-sources");
  const canRead = hasPermission(me.data, "read-adapters");
  const adapters = useQuery({ ...adaptersQuery(), enabled: canRead });
  // Only an administrator may read the adapter sources (FR-090, spec 034).
  const sources = useQuery({ ...adapterSourcesQuery(), enabled: canManageSources });
  const [open, setOpen] = useState<{ key: string; value: Open }>();
  // The answer of the last install or check. It stays above the list in every side entry.
  const [outcome, setOutcome] = useState<InstallOutcome>();
  // Counts the answers, so that each answer starts a new panel, even for the same version: the
  // install after a check then starts with the reason of that check.
  const [answers, setAnswers] = useState(0);
  const invalidate = useInvalidateAdapters();
  const headingRef = useRef<HTMLHeadingElement>(null);

  const selected = selectedOf(search, canManageSources);
  const selectedKey = keyOf(selected);
  const list = adapters.data ?? [];
  const saved = canManageSources ? sources.data : undefined;
  const side = sideSources(list, saved);
  const source =
    selected.kind === "source" ? side.find((s) => s.name === selected.name) : undefined;
  const current = open?.key === selectedKey ? open.value : undefined;

  const count = (key: string) => list.filter((a) => originKey(a) === key).length;
  const shown =
    selected.kind === "all" || selected.kind === "add"
      ? list
      : list.filter((a) => originKey(a) === selectedKey);

  function canUpdate(adapter: Adapter) {
    const origin = adapter.active?.source;
    return (
      origin?.kind === "adapter-source" &&
      side.some((item) => (item.saved || !canManageSources) && item.name === origin.adapter_source)
    );
  }

  function choose(next: Selected) {
    setOpen(undefined);
    void navigate({ to: "/adapters", search: searchOf(next) });
  }

  /** Closes what is open and returns the focus to the control that opened it. */
  function close(trigger?: string) {
    setOpen(undefined);
    requestAnimationFrame(() => {
      const target = trigger ? document.querySelector<HTMLElement>(trigger) : null;
      (target ?? headingRef.current)?.focus();
    });
  }

  /** Shows the answer of an install or a check; the list shows a new active version. */
  function answered(next: InstallOutcome) {
    setOpen(undefined);
    setOutcome(next);
    setAnswers((n) => n + 1);
    void invalidate();
  }

  function sourceAdded(item: AdapterSource) {
    client.setQueryData(adapterSourcesQuery().queryKey, (old: AdapterSource[] | undefined) =>
      old?.some((s) => s.name === item.name) ? old : [...(old ?? []), item]
    );
  }

  const answerPanel = outcome ? (
    <AnswerPanel
      key={answers}
      outcome={outcome}
      canInstall={canInstall}
      onAnswer={answered}
      onClose={() => setOutcome(undefined)}
    />
  ) : null;

  let heading: ReactNode = null;
  if (selected.kind === "source") {
    heading = (
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="font-mono font-semibold text-base [overflow-wrap:anywhere]">
            {selected.name}
          </h2>
          {source ? (
            <SourceFacts canManageSources={canManageSources} source={source} count={shown.length} />
          ) : (
            <p className="text-subtle text-xs">No adapter source has this name.</p>
          )}
        </div>
        {canInstall && source && (source.saved || !canManageSources) && (
          <Button
            size="sm"
            variant="primary"
            className="max-sm:h-11"
            data-source-install=""
            isDisabled={current?.type === "install"}
            onPress={() => setOpen({ key: selectedKey, value: { type: "install" } })}
          >
            {`Install from ${source.name}`}
          </Button>
        )}
      </header>
    );
  } else if (selected.kind !== "add") {
    const words = ALL_HEADING;
    // An Adapter Manager who cannot read the adapter sources names a saved source to install from.
    const typedInstall = canInstall && !canManageSources;
    heading = (
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="font-semibold text-base">{words.title}</h2>
          <p className="max-w-[70ch] text-pretty text-subtle text-xs">{words.text}</p>
        </div>
        {typedInstall && (
          <Button
            size="sm"
            variant="outline"
            className="max-sm:h-11"
            data-source-install=""
            isDisabled={current?.type === "install"}
            onPress={() => setOpen({ key: selectedKey, value: { type: "install" } })}
          >
            Install from a saved source
          </Button>
        )}
      </header>
    );
  }

  let slot: ReactNode = null;
  if (canInstall && current?.type === "install" && source && (source.saved || !canManageSources)) {
    slot = (
      <InListFrame
        title={
          <>
            Install from <span className="font-mono">{source.name}</span>
          </>
        }
        onEscape={() => close("[data-source-install]")}
      >
        <SourceInstall
          source={source}
          preset={current.preset}
          onClose={() => close("[data-source-install]")}
          onAnswer={answered}
        />
      </InListFrame>
    );
  } else if (
    canInstall &&
    !canManageSources &&
    selected.kind === "all" &&
    current?.type === "install"
  ) {
    slot = (
      <InListFrame
        title="Install from a saved source"
        onEscape={() => close("[data-source-install]")}
      >
        <SourceInstall onClose={() => close("[data-source-install]")} onAnswer={answered} />
      </InListFrame>
    );
  }

  let main: ReactNode;
  if (adapters.isError && !adapters.data) {
    main = <ErrorPanel error={adapters.error} onRetry={() => void adapters.refetch()} />;
  } else if (adapters.isPending) {
    main = (
      <div aria-busy="true" className="flex flex-col gap-2">
        <span className="sr-only">Loading the adapters</span>
        <Bar className="h-12 w-full" />
        <Bar className="h-12 w-full" />
        <Bar className="h-12 w-full" />
      </div>
    );
  } else if (selected.kind === "add") {
    main = (
      <Card className="bg-content bg-none p-0">
        <InListFrame title="Add an adapter source" onEscape={() => choose({ kind: "all" })}>
          <AddSourceForm
            saved={sources.data ?? []}
            onCancel={() => choose({ kind: "all" })}
            onAdded={(item) => {
              sourceAdded(item);
              // The journey goes on: the new source is selected, with its install open.
              const next: Selected = { kind: "source", name: item.name };
              setOpen({ key: keyOf(next), value: { type: "install" } });
              void navigate({ to: "/adapters", search: searchOf(next) });
            }}
          />
        </InListFrame>
      </Card>
    );
  } else {
    main = (
      <>
        {heading}
        <Card className="bg-content bg-none p-0">
          <ul aria-label="Adapters" className="divide-y">
            {slot && <li className="bg-content-muted/50">{slot}</li>}
            {shown.map((adapter) => (
              <AdapterRow
                key={adapter.name}
                adapter={adapter}
                now={now}
                showOrigin={selected.kind === "all"}
                action={
                  canInstall &&
                  canUpdate(adapter) && (
                    <Button
                      size="xs"
                      variant="outline"
                      className={cn(FOCUS_RAC, "pointer-coarse:min-h-11")}
                      aria-label={`Update ${adapter.name}`}
                      data-adapter-update={adapter.name}
                      isDisabled={current?.type === "update" && current.name === adapter.name}
                      onPress={() =>
                        setOpen({ key: selectedKey, value: { type: "update", name: adapter.name } })
                      }
                    >
                      Update
                    </Button>
                  )
                }
              >
                {canInstall && current?.type === "update" && current.name === adapter.name && (
                  <UpdatePanel
                    adapter={adapter}
                    side={side}
                    canManageSources={canManageSources}
                    onClose={() => close(`[data-adapter-update="${CSS.escape(adapter.name)}"]`)}
                    onAnswer={answered}
                  />
                )}
              </AdapterRow>
            ))}
            {shown.length === 0 && !slot && (
              <li className="px-4 py-6 text-foreground-muted text-sm">
                {selected.kind === "source"
                  ? "No adapter installed from this source yet."
                  : "No adapter here yet."}
              </li>
            )}
          </ul>
        </Card>
      </>
    );
  }

  if (me.isError) return <ErrorPanel level="page" error={me.error} onRetry={() => me.refetch()} />;
  if (me.isPending) return <PageMessage title="Loading adapters" />;
  if (!canRead)
    return (
      <PageMessage alert title="Adapter access required">
        This Sync API does not let your account view adapters. Every signed-in account can view them
        on a Sync API with built-in roles.
      </PageMessage>
    );

  return (
    <>
      <header className="flex flex-col gap-1.5 pt-8 pb-6">
        <h1
          ref={headingRef}
          tabIndex={-1}
          className="text-balance font-semibold text-2xl tracking-tight outline-none"
        >
          Adapters
        </h1>
        <p className="max-w-[80ch] text-pretty text-foreground-muted">
          The adapters that runs use to read a source system. Each adapter has one active version;
          the runs that start use it.
        </p>
      </header>
      {canManageSources && sources.isError && (
        <div className="mb-4">
          <Notice
            tone="danger"
            role="alert"
            title="The adapter sources cannot be read"
            action={
              <Button size="xs" variant="outline" onPress={() => void sources.refetch()}>
                Try again
              </Button>
            }
          >
            <p>Until they are read, no adapter source offers an install.</p>
          </Notice>
        </div>
      )}
      {me.data && !canInstall && (
        <div className="mb-4">
          <Notice role="note">
            <p>Ask an Adapter Manager to install an adapter version.</p>
          </Notice>
        </div>
      )}
      <div className="grid gap-6 md:grid-cols-[15rem_minmax(0,1fr)]">
        <nav aria-label="Where adapters come from" className="md:sticky md:top-16 md:self-start">
          <ul className="flex gap-1 overflow-x-auto pb-1 md:flex-col md:overflow-visible md:pb-0">
            <SideItem
              label="All adapters"
              entry="all"
              count={list.length}
              current={selected.kind === "all"}
              onPress={() => choose({ kind: "all" })}
            />
            {side.map((s) => (
              <SideItem
                key={s.name}
                mono
                label={s.name}
                entry={`source:${s.name}`}
                detail={
                  s.tokenSet === null
                    ? s.saved
                      ? "Git repository"
                      : canManageSources
                        ? "Git repository · not saved"
                        : "Git repository"
                    : s.tokenSet
                      ? "Git repository · token set"
                      : "Git repository · public"
                }
                count={count(`source:${s.name}`)}
                current={selected.kind === "source" && selected.name === s.name}
                onPress={() => choose({ kind: "source", name: s.name })}
              />
            ))}
            {canManageSources && (
              <SideItem
                add
                label="Add a source"
                entry="add"
                current={selected.kind === "add"}
                onPress={() => choose({ kind: "add" })}
              />
            )}
          </ul>
        </nav>
        <div className="flex min-w-0 flex-col gap-3">
          {answerPanel && <Card className="bg-content bg-none p-0">{answerPanel}</Card>}
          {main}
        </div>
      </div>
    </>
  );
}
