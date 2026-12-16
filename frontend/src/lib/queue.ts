/* Fila de downloads: um "store" simples fora do React (useSyncExternalStore), para que o hook de download e o
   popover da fila compartilhem o mesmo estado sem prop drilling. */

import { useSyncExternalStore } from "react";
import { formatBytes } from "./format";

export type MediaType = "video" | "audio" | "image" | "file";

export interface QueueItem {
  id: number;
  name: string;
  mediaType?: MediaType;
  startedAt: number;
  endedAt: number | null;
  downloaded: number;
  /** Tamanho total em bytes; null enquanto o servidor ainda não sabe (a barra fica indeterminada). */
  total: number | null;
  state: "running" | "done" | "error";
  cancel: (() => void) | null;
  error?: string;
}

let items: QueueItem[] = [];
let isQueueOpen = false;
let nextId = 1;
const listeners = new Set<() => void>();

const emit = () => {
  listeners.forEach((listener) => listener());
};

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export function toggleQueuePopover() {
  isQueueOpen = !isQueueOpen;
  emit();
}

export function setQueuePopoverOpen(open: boolean) {
  isQueueOpen = open;
  emit();
}

export function useQueueOpen(): boolean {
  return useSyncExternalStore(subscribe, () => isQueueOpen);
}

export function useQueue(): QueueItem[] {
  return useSyncExternalStore(subscribe, () => items);
}

export function addQueueItem(init: {
  name: string;
  mediaType?: MediaType;
  cancel: () => void;
}): number {
  const id = nextId++;
  // Itens concluídos saem da lista quando um novo download começa; os que falharam ficam até serem dispensados.
  const keep = items.filter((item) => item.state !== "done");
  items = [
    ...keep,
    {
      id,
      name: init.name,
      mediaType: init.mediaType ?? "video",
      startedAt: performance.now(),
      endedAt: null,
      downloaded: 0,
      total: null,
      state: "running",
      cancel: init.cancel,
    },
  ];
  emit();
  return id;
}

export function updateQueueItem(
  id: number,
  patch: Partial<
    Pick<QueueItem, "name" | "downloaded" | "total" | "state" | "error">
  >,
) {
  if (!items.some((i) => i.id === id && i.state === "running")) return;
  items = items.map((i) => {
    if (i.id !== id) return i;
    const nextState = patch.state ?? i.state;
    return {
      ...i,
      ...patch,
      state: nextState,
      cancel: nextState === "running" ? i.cancel : null,
      endedAt: nextState === "running" ? i.endedAt : performance.now(),
    };
  });
  emit();
}

export function finishQueueItem(
  id: number,
  result: { name?: string; size?: number },
) {
  if (!items.some((i) => i.id === id && i.state === "running")) return;
  items = items.map((i) => {
    if (i.id !== id) return i;
    const size = result.size ?? i.downloaded;
    return {
      ...i,
      name: result.name ?? i.name,
      downloaded: size,
      total: size,
      endedAt: performance.now(),
      state: "done",
      cancel: null,
    };
  });
  emit();
}

export function dismissQueueItem(id: number) {
  const target = items.find((i) => i.id === id);
  if (target?.state === "running" && target.cancel) {
    target.cancel();
  }
  items = items.filter((i) => i.id !== id);
  emit();
}

export function removeQueueItem(id: number) {
  items = items.filter((i) => i.id !== id);
  emit();
}

/** Porcentagem 0–100 calculada a partir dos bytes; 0 quando o tamanho total ainda é desconhecido. */
export function getItemPercentage(item: QueueItem): number {
  if (item.state === "done") return 100;
  if (item.total && item.total > 0) {
    return Math.max(0, Math.min(100, (item.downloaded / item.total) * 100));
  }
  return 0;
}

export function formatTransfer(
  downloaded: number,
  total: number | null,
): string {
  if (total && total > 0 && downloaded < total) {
    return `${formatBytes(downloaded)} / ${formatBytes(total)}`;
  }
  return formatBytes(downloaded || total || 0);
}

export function clearQueueForTests() {
  items = [];
  isQueueOpen = false;
  nextId = 1;
  emit();
}
