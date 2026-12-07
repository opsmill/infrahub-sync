/*
 * The Adapters page, "Sources on the side" (spec 031, decision of 2026-12-01,
 * contracts/web-interface.md). A side column lists where adapters come from; choosing an entry
 * filters the list and shows what the entry is. Adapter Managers install and update versions. Administrators may also add sources.
 */
import { Button, Card } from "@infrahub/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { type ReactNode, useRef, useState } from "react";
import { cn } from "tailwind-variants";

import {
  adapterBuildQuery,
  adapterSourcesQuery,
  adaptersQuery,
  hasPermission,
  meQuery,
} from "#/api/queries";
import type { Adapter, AdapterSource, BuildJob } from "#/api/types";
import { FOCUS_RAC } from "#/components/classes";
import { Bar, ErrorPanel, Notice, PageMessage } from "#/components/page";
import { isOpsmillAddress, originOf, type SideSource, sideSources } from "#/domain/adapters";
import { formatRelative, useNow } from "#/lib/time";
import { useDocumentTitle } from "#/lib/title";

import { BuildPanel } from "./BuildPanel";
import { InListFrame } from "./parts";
import { AddSourceForm, type InstallPreset, SourceInstall } from "./SourceForms";
import { keyOf, type Selected, searchOf, selectedOf } from "./search";
import { UpdatePanel } from "./UpdatePanel";
import { type Dropped, ZipDrop, ZipReview } from "./ZipParts";

/** What is open in the list of the selected entry. */
type Open =
  | { type: "install"; preset?: InstallPreset }
  | { type: "update"; name: string }
  | { type: "zip"; dropped: Dropped; round: number };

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
  if (s.kind === "image") return "from the Sync image";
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
  if (s.kind === "file")
    return a.reserved_name_override ? "prebuilt file under a reserved name" : "prebuilt file";
  return "source archive";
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
            {adapter.newer_maintained_version && (
              <> · {adapter.newer_maintained_version} added by a start, not active</>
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

const HEADINGS: Record<"all" | "image" | "files", { title: string; text: string }> = {
  all: {
    title: "All adapters",
    text: "Choose where to install from on the side: an adapter source, or a .zip file.",
  },
  image: {
    title: "Sync image",
    text: "Shipped with this version of Sync. Update one from the OpsMill repository, or with its release file.",
  },
  files: {
    title: "Uploaded files",
    text: "Prebuilt files and source archives. The page reads each .zip to tell which.",
  },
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
  const prebuiltInstalls = me.data !== undefined && me.data.prebuilt_installs !== false;
  const sourceBuilds = me.data?.source_builds !== false;
  const adapters = useQuery({ ...adaptersQuery(), enabled: canRead });
  // Only an administrator may read the adapter sources (FR-090).
  const sources = useQuery({ ...adapterSourcesQuery(), enabled: canManageSources });
  const [open, setOpen] = useState<{ key: string; value: Open }>();
  const headingRef = useRef<HTMLHeadingElement>(null);

  const selected = selectedOf(search, canManageSources && sourceBuilds, prebuiltInstalls);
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
    if (prebuiltInstalls) return true;
    const origin = adapter.active?.source;
    return (
      sourceBuilds &&
      ((origin?.kind === "image" &&
        (canManageSources || side.some((item) => isOpsmillAddress(item.address)))) ||
        (origin?.kind === "adapter-source" &&
          side.some(
            (item) => (item.saved || !canManageSources) && item.name === origin.adapter_source
          )))
    );
  }

  function choose(next: Selected) {
    setOpen(undefined);
    void navigate({ to: "/adapters", search: searchOf(next, search.build) });
  }

  /** Closes what is open and returns the focus to the control that opened it. */
  function close(trigger?: string) {
    setOpen(undefined);
    requestAnimationFrame(() => {
      const target = trigger ? document.querySelector<HTMLElement>(trigger) : null;
      (target ?? headingRef.current)?.focus();
    });
  }

  /** The page follows a new build job: it is in the address, so it outlives this view. */
  function follow(job: BuildJob) {
    client.setQueryData(adapterBuildQuery(job.build_job_id).queryKey, job);
    setOpen(undefined);
    void navigate({
      to: "/adapters",
      search: searchOf(selected, job.build_job_id),
      replace: true,
    });
  }

  function sourceAdded(item: AdapterSource) {
    client.setQueryData(adapterSourcesQuery().queryKey, (old: AdapterSource[] | undefined) =>
      old?.some((s) => s.name === item.name) ? old : [...(old ?? []), item]
    );
  }

  const buildPanel =
    search.build && hasPermission(me.data, "read-adapter-builds") ? (
      <BuildPanel
        key={search.build}
        buildJobId={search.build}
        canBuild={canInstall && sourceBuilds}
        canChangeTag={(job) =>
          job.source.kind === "adapter-source" &&
          side.some((s) => (s.saved || !canManageSources) && s.name === job.source.adapter_source)
        }
        onClose={() =>
          void navigate({ to: "/adapters", search: searchOf(selected), replace: true })
        }
        onStarted={follow}
        onChangeTag={(job) => {
          const name = job.source.adapter_source ?? "";
          const next: Selected = { kind: "source", name };
          setOpen({
            key: keyOf(next),
            value: {
              type: "install",
              preset: {
                tag: job.source.reference ?? "",
                directory: job.source.directory ?? "",
                tagIsPrefix: false,
              },
            },
          });
          void navigate({ to: "/adapters", search: searchOf(next) });
        }}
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
        {canInstall && sourceBuilds && source && (source.saved || !canManageSources) && (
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
    const words = HEADINGS[selected.kind];
    heading = (
      <header className="flex min-w-0 flex-col gap-0.5">
        <h2 className="font-semibold text-base">{words.title}</h2>
        <p className="max-w-[70ch] text-pretty text-subtle text-xs">
          {prebuiltInstalls
            ? words.text
            : selected.kind === "image"
              ? "Shipped with this version of Sync."
              : "Choose an adapter source to install from."}
        </p>
      </header>
    );
  }

  let slot: ReactNode = null;
  if (
    canInstall &&
    sourceBuilds &&
    current?.type === "install" &&
    source &&
    (source.saved || !canManageSources)
  ) {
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
          onJob={follow}
        />
      </InListFrame>
    );
  } else if (canInstall && prebuiltInstalls && current?.type === "zip") {
    slot = (
      <ZipReview
        key={current.round}
        dropped={current.dropped}
        adapters={list}
        onClose={() => close()}
        onJob={follow}
      />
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
              void navigate({ to: "/adapters", search: searchOf(next, search.build) });
            }}
          />
        </InListFrame>
      </Card>
    );
  } else {
    main = (
      <>
        {heading}
        {selected.kind === "all" &&
          canInstall &&
          sourceBuilds &&
          !canManageSources &&
          (current?.type === "install" ? (
            <InListFrame
              title="Install from a saved source"
              onEscape={() => close("[data-source-install]")}
            >
              <SourceInstall onClose={() => close("[data-source-install]")} onJob={follow} />
            </InListFrame>
          ) : (
            <Button
              size="sm"
              variant="outline"
              data-source-install=""
              onPress={() => setOpen({ key: selectedKey, value: { type: "install" } })}
            >
              Install from a saved source
            </Button>
          ))}
        {canInstall && selected.kind === "files" && current?.type !== "zip" && (
          <ZipDrop
            sourceBuilds={sourceBuilds}
            onDropped={(dropped) =>
              setOpen({ key: selectedKey, value: { type: "zip", dropped, round: Date.now() } })
            }
          />
        )}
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
                    canManageSources={canManageSources}
                    prebuiltInstalls={prebuiltInstalls}
                    sourceBuilds={sourceBuilds}
                    adapter={adapter}
                    side={side}
                    saved={sources.data ?? []}
                    adapters={list}
                    onClose={() => close(`[data-adapter-update="${CSS.escape(adapter.name)}"]`)}
                    onJob={follow}
                    onSourceAdded={sourceAdded}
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
            <SideItem
              label="Sync image"
              entry="image"
              count={count("image")}
              current={selected.kind === "image"}
              onPress={() => choose({ kind: "image" })}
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
            {prebuiltInstalls && (
              <SideItem
                label="Uploaded files"
                entry="files"
                detail="Prebuilt files and source archives"
                count={count("files")}
                current={selected.kind === "files"}
                onPress={() => choose({ kind: "files" })}
              />
            )}
            {canManageSources && sourceBuilds && (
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
          {buildPanel && <Card className="bg-content bg-none p-0">{buildPanel}</Card>}
          {main}
        </div>
      </div>
    </>
  );
}
