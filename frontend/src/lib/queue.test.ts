import { act, renderHook } from "@testing-library/react";

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  addQueueItem,
  clearQueueForTests,
  dismissQueueItem,
  finishQueueItem,
  formatTransfer,
  getItemPercentage,
  updateQueueItem,
  useQueue,
} from "./queue";

beforeEach(() => {
  act(() => {
    clearQueueForTests();
  });
});

function start(name = "video.mp4", cancel = () => {}) {
  let id!: ReturnType<typeof addQueueItem>;
  act(() => {
    id = addQueueItem({ name, cancel });
  });
  return id;
}

describe("fila de downloads: porcentagem", () => {
  // Regressão: o campo `progress` (nunca atualizado) tinha prioridade sobre os bytes e a barra ficava em 0%.
  it("é calculada a partir de downloaded/total", () => {
    const hook = renderHook(() => useQueue());
    const id = start();
    act(() => updateQueueItem(id, { downloaded: 50, total: 100 }));
    expect(getItemPercentage(hook.result.current[0])).toBe(50);
  });

  it("fica em 0 enquanto o total é desconhecido e limita a 100", () => {
    const hook = renderHook(() => useQueue());
    const id = start();
    act(() => updateQueueItem(id, { downloaded: 500 }));
    expect(getItemPercentage(hook.result.current[0])).toBe(0);
    act(() => updateQueueItem(id, { total: 100 }));
    expect(getItemPercentage(hook.result.current[0])).toBe(100);
  });

  it("item concluído vale 100", () => {
    const hook = renderHook(() => useQueue());
    const id = start();
    act(() => finishQueueItem(id, { size: 10 }));
    expect(getItemPercentage(hook.result.current[0])).toBe(100);
  });
});

describe("fila de downloads: estados", () => {
  it("finishQueueItem fixa nome, tamanho e remove o cancelamento", () => {
    const hook = renderHook(() => useQueue());
    const id = start("a");
    act(() => finishQueueItem(id, { name: "b.mp4", size: 42 }));
    expect(hook.result.current[0]).toMatchObject({
      name: "b.mp4",
      downloaded: 42,
      total: 42,
      state: "done",
      cancel: null,
    });
    expect(hook.result.current[0].endedAt).not.toBeNull();
  });

  it("um item que já terminou ignora atualizações tardias", () => {
    const hook = renderHook(() => useQueue());
    const id = start();
    act(() => updateQueueItem(id, { state: "error", error: "falhou" }));
    act(() => updateQueueItem(id, { downloaded: 9, state: "running" }));
    act(() => finishQueueItem(id, { size: 5 }));
    expect(hook.result.current[0]).toMatchObject({
      state: "error",
      error: "falhou",
      downloaded: 0,
    });
  });

  it("novo download limpa os concluídos, mas mantém os que falharam", () => {
    const hook = renderHook(() => useQueue());
    const done = start("ok");
    const bad = start("ruim");
    act(() => finishQueueItem(done, { size: 1 }));
    act(() => updateQueueItem(bad, { state: "error", error: "x" }));
    act(() => {
      start("novo");
    });
    expect(hook.result.current.map((i) => i.name)).toEqual(["ruim", "novo"]);
  });

  it("dispensar um item em andamento chama o cancelamento uma vez", () => {
    const cancel = vi.fn();
    const hook = renderHook(() => useQueue());
    const id = start("a", cancel);
    act(() => dismissQueueItem(id));
    expect(cancel).toHaveBeenCalledTimes(1);
    expect(hook.result.current).toHaveLength(0);
  });

  it("dispensar um item concluído não cancela nada", () => {
    const cancel = vi.fn();
    const id = start("a", cancel);
    act(() => finishQueueItem(id, { size: 1 }));
    act(() => dismissQueueItem(id));
    expect(cancel).not.toHaveBeenCalled();
  });
});

describe("formatTransfer", () => {
  it("mostra 'baixado / total' enquanto falta, e só o total ao terminar", () => {
    expect(formatTransfer(1024, 2048)).toBe("1.0 KB / 2.0 KB");
    expect(formatTransfer(2048, 2048)).toBe("2.0 KB");
    expect(formatTransfer(0, null)).toBe("0 B");
  });
});
