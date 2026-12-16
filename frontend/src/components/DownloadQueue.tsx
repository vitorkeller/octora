import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";
import {
  AlertCircle,
  ArrowDown,
  Check,
  File,
  Film,
  Image as ImageIcon,
  Loader2,
  Music,
  X,
} from "lucide-react";

import {
  dismissQueueItem,
  formatTransfer,
  getItemPercentage,
  setQueuePopoverOpen,
  toggleQueuePopover,
  useQueue,
  useQueueOpen,
  type MediaType,
  type QueueItem,
} from "@/lib/queue";

const MEDIA_ICONS: Record<MediaType, typeof Film> = {
  video: Film,
  audio: Music,
  image: ImageIcon,
  file: File,
};

function QueueRow({ item }: { item: QueueItem }) {
  const Icon = MEDIA_ICONS[item.mediaType ?? "video"];
  const isRunning = item.state === "running";
  const isDone = item.state === "done";
  const isError = item.state === "error";
  const hasKnownTotal = typeof item.total === "number" && item.total > 0;
  const pct = hasKnownTotal
    ? Math.min(100, Math.max(0, getItemPercentage(item)))
    : 0;

  return (
    <li className="group relative flex items-center justify-between gap-2 border-b border-border/60 py-2.5 last:border-none last:pb-1">
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex items-center gap-1.5">
          <Icon className="size-[17px] shrink-0 stroke-[1.75] text-foreground/85" />
          <span
            title={item.name}
            className="truncate font-mono text-[13px] font-semibold text-foreground"
          >
            {item.name}
          </span>
        </div>

        {isRunning && (
          <div
            role="progressbar"
            aria-label={`Progresso de ${item.name}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={hasKnownTotal ? Math.round(pct) : undefined}
            className="relative h-[6px] w-full overflow-hidden rounded-full bg-secondary"
          >
            {hasKnownTotal ? (
              <div
                className="h-full rounded-full bg-destructive transition-[width] duration-200"
                style={{ width: `${pct}%` }}
              />
            ) : (
              <div
                className="h-full w-2/5 rounded-full bg-destructive"
                style={{
                  animation: "octora-indeterminate 1.2s ease-in-out infinite",
                }}
              />
            )}
          </div>
        )}

        <div className="flex items-center gap-1.5 pb-1 font-mono text-[12px] text-muted-foreground tabular-nums">
          {isRunning && (
            <>
              <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" />
              <span>
                baixando: {formatTransfer(item.downloaded, item.total)}
                {hasKnownTotal ? ` (${Math.round(pct)}%)` : ""}
              </span>
            </>
          )}

          {isDone && (
            <>
              <Check className="size-3.5 shrink-0 stroke-[2.2] text-ok" />
              <span>{formatTransfer(item.downloaded, item.total)}</span>
            </>
          )}

          {isError && (
            <>
              <AlertCircle className="size-3.5 shrink-0 stroke-[2] text-destructive" />
              <span className="truncate text-destructive">
                {item.error || "Falha no download"}
              </span>
            </>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1">
        <button
          type="button"
          onClick={() => dismissQueueItem(item.id)}
          aria-label={
            isRunning
              ? `Cancelar download de ${item.name}`
              : `Remover ${item.name} da lista`
          }
          title={isRunning ? "Cancelar download" : "Remover"}
          className="grid size-7 cursor-pointer place-items-center rounded-md text-destructive transition-colors hover:bg-accent"
        >
          <X className="size-4" />
        </button>
      </div>
    </li>
  );
}

export function DownloadQueue() {
  const items = useQueue();
  const isOpen = useQueueOpen();
  const location = useLocation();
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setQueuePopoverOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setQueuePopoverOpen(false);
    };
    const onPointerDown = (e: PointerEvent) => {
      if (
        containerRef.current &&
        e.target instanceof Node &&
        !containerRef.current.contains(e.target)
      ) {
        setQueuePopoverOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("pointerdown", onPointerDown);
    };
  }, [isOpen]);

  const runningCount = items.filter((i) => i.state === "running").length;
  const hasRunning = runningCount > 0;

  useEffect(() => {
    if (!hasRunning) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [hasRunning]);

  const activeOrDone = items.filter((i) => i.state !== "error");
  const totalProgress = activeOrDone.length
    ? activeOrDone.reduce((acc, item) => acc + getItemPercentage(item), 0) /
      activeOrDone.length
    : 0;

  const isCompleted =
    activeOrDone.length > 0 && totalProgress >= 100 && !hasRunning;
  const isIndeterminate = hasRunning && totalProgress === 0;

  const radius = 16;
  const circumference = 2 * Math.PI * radius;
  const strokeDashoffset =
    circumference - (totalProgress / 100) * circumference;

  const buttonLabel = hasRunning
    ? `Fila de downloads (${runningCount} ${runningCount === 1 ? "ativo" : "ativos"})`
    : items.length > 0
      ? `Fila de downloads (${items.length} ${items.length === 1 ? "item" : "itens"})`
      : "Abrir fila de downloads";

  return (
    <div
      ref={containerRef}
      id="processing-queue"
      className="pointer-events-none fixed top-0 right-0 z-50 flex flex-col items-end gap-2.5 p-3 pt-[max(0.75rem,env(safe-area-inset-top))] max-md:left-0 max-md:p-2"
    >
      <button
        id="processing-status"
        type="button"
        onClick={toggleQueuePopover}
        aria-expanded={isOpen}
        aria-controls="processing-popover"
        aria-label={buttonLabel}
        title={buttonLabel}
        className={`pointer-events-auto relative grid size-[38px] cursor-pointer place-items-center rounded-full border border-border bg-card shadow-md transition-transform active:scale-90 ${
          isCompleted ? "ring-2 ring-destructive/80" : ""
        }`}
      >
        {(hasRunning || isCompleted) && (
          <svg
            className={`pointer-events-none absolute inset-0 size-full -rotate-90 ${
              isIndeterminate ? "animate-spin" : ""
            }`}
            viewBox="0 0 38 38"
          >
            <circle
              cx="19"
              cy="19"
              r={radius}
              fill="none"
              strokeWidth="3"
              className="stroke-destructive transition-[stroke-dashoffset] duration-200"
              strokeDasharray={
                isIndeterminate ? "25 75" : `${circumference} ${circumference}`
              }
              strokeDashoffset={isIndeterminate ? 0 : strokeDashoffset}
              strokeLinecap="round"
            />
          </svg>
        )}

        <span
          className={`grid size-6 place-items-center rounded-full transition-colors ${
            isCompleted
              ? "bg-destructive text-white"
              : "bg-secondary text-foreground"
          }`}
        >
          <ArrowDown className="size-4 stroke-[1.75]" />
        </span>
      </button>

      {isOpen && (
        <div
          id="processing-popover"
          role="region"
          aria-label="Fila de processamento"
          className="pointer-events-auto w-[min(460px,calc(100vw-1.5rem))] rounded-2xl border border-border bg-popover pt-4 pr-4 pb-2 pl-4 text-popover-foreground shadow-2xl animate-in fade-in-0 zoom-in-95 slide-in-from-top-2 duration-200 max-md:fixed max-md:inset-x-2 max-md:bottom-20 max-md:top-auto max-md:w-auto max-md:slide-in-from-bottom-2"
        >
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="text-[15px] font-semibold tracking-tight text-foreground">
              Fila de Downloads
            </h2>
          </div>

          {items.length > 0 ? (
            <ul className="flex max-h-[55vh] flex-col overflow-y-auto pr-0.5">
              {items.map((item) => (
                <QueueRow key={item.id} item={item} />
              ))}
            </ul>
          ) : (
            <div className="flex flex-col items-center justify-center gap-3 px-5 pt-5 pb-8 text-center select-none">
              <img
                src="/octora/octora-black.svg"
                alt="octora"
                draggable={false}
                className="block h-28 w-auto object-contain dark:hidden"
              />
              <img
                src="/octora/octora-white.svg"
                alt="octora"
                draggable={false}
                className="hidden h-28 w-auto object-contain dark:block"
              />
              <p className="text-xs text-muted-foreground">
                Nenhum download na fila no momento.
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
