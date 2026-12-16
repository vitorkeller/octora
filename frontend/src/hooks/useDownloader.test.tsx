import { act, renderHook } from "@testing-library/react";

import { useDownloader } from "@/hooks/useDownloader";
import * as api from "@/lib/api";
import { clearQueueForTests, dismissQueueItem, useQueue } from "@/lib/queue";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  analyzeUrl: vi.fn(),
  streamDownload: vi.fn(),
}));

const analysis = {
  summary: { success: true, title: "Vídeo", video_count: 1, images_count: 0 },
  qualities: [],
  tiers: [
    {
      label: "720p",
      height: 720,
      available: true,
      exact: true,
      selector: "s",
      selector_mute: "m",
    },
  ],
  default_tier: "720p",
  subtitles: [],
  logs: "",
};

function useBoth() {
  return { d: useDownloader(), queue: useQueue() };
}

async function analyzed() {
  vi.mocked(api.analyzeUrl).mockResolvedValue(analysis as never);
  const hook = renderHook(useBoth);
  await act(async () => {
    await hook.result.current.d.analyze("https://a.com/v");
  });
  return hook;
}

let clicks: string[];
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
  clicks = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    clicks.push(this.getAttribute("href") ?? "");
  });
});
afterEach(() => {
  act(() => clearQueueForTests());
  vi.restoreAllMocks();
  vi.useRealTimers();
});

type F = {
  kind: string;
  filename: string;
  download_url: string;
  size_bytes: number;
};
const completeWith = (
  files: F[],
  failed: unknown[] = [],
  processingMs = 4200,
) =>
  vi.mocked(api.streamDownload).mockImplementation(async (_fd, onMessage) => {
    void onMessage({
      type: "progress",
      index: 0,
      filename: files[0].filename,
      downloaded_bytes: 500,
      total_bytes: 1000,
    } as never); // síncrono, sem esperar
    if (processingMs) await vi.advanceTimersByTimeAsync(processingMs); // tempo "de processamento"
    await onMessage({
      type: "complete",
      download_url: files[0].download_url,
      files,
      failed,
    } as never);
  });

/** Stream que só termina quando a requisição é abortada (como o fetch de verdade). */
function hangingStream() {
  let aborted = false;
  vi.mocked(api.streamDownload).mockImplementation(
    (_fd, onMessage, signal) =>
      new Promise<void>((_resolve, reject) => {
        void onMessage({
          type: "progress",
          index: 0,
          filename: "a.mp4",
          downloaded_bytes: 100,
          total_bytes: 1000,
        } as never);
        signal?.addEventListener("abort", () => {
          aborted = true;
          reject(new DOMException("The operation was aborted.", "AbortError"));
        });
      }),
  );
  return () => aborted;
}

describe("useDownloader: fila e fim do download", () => {
  it("não mostra status nem barra de progresso durante o download", async () => {
    const hook = await analyzed();
    hangingStream();
    await act(async () => {
      void hook.result.current.d.download();
    });
    expect(hook.result.current.d.status.text).toBe(""); // nada de "Preparando o download…"
    expect("progress" in hook.result.current.d).toBe(false);
    expect(hook.result.current.d.downloadLabel).toBe("Processando…"); // sem porcentagem
    expect(hook.result.current.d.busy).toBe(true);
  });

  it("entra na fila ao clicar e acompanha nome e bytes do servidor", async () => {
    const hook = await analyzed();
    hangingStream();
    await act(async () => {
      void hook.result.current.d.download();
    });
    expect(hook.result.current.queue).toHaveLength(1);
    expect(hook.result.current.queue[0]).toMatchObject({
      name: "a.mp4",
      state: "running",
      downloaded: 100,
      total: 1000,
    });
  });

  it("ao terminar: item concluído com o tempo total e download automático exatamente uma vez", async () => {
    const hook = await analyzed();
    completeWith([
      {
        kind: "video",
        filename: "a.mp4",
        download_url: "/file/t1",
        size_bytes: 1000,
      },
    ]);
    await act(async () => {
      const run = hook.result.current.d.download();
      await vi.advanceTimersByTimeAsync(10_000);
      await run;
    });
    const item = hook.result.current.queue[0];
    expect(item).toMatchObject({
      state: "done",
      name: "a.mp4",
      downloaded: 1000,
      total: 1000,
      cancel: null,
    });
    expect((item.endedAt as number) - item.startedAt).toBeGreaterThanOrEqual(
      4200,
    );
    expect((item.endedAt as number) - item.startedAt).toBeLessThan(5000);
    expect(hook.result.current.d.status.text).toBe(""); // nada de "Download concluído"
    expect(clicks).toEqual(["/file/t1"]);
    expect(hook.result.current.d.busy).toBe(false);
  });

  it("vários arquivos: baixa todos, cada um uma vez, em ordem; a fila mostra um item só", async () => {
    const hook = await analyzed();
    completeWith([
      {
        kind: "video",
        filename: "a.mp4",
        download_url: "/file/1",
        size_bytes: 10,
      },
      {
        kind: "video",
        filename: "b.mp4",
        download_url: "/file/2",
        size_bytes: 20,
      },
      {
        kind: "subtitle",
        filename: "b.srt",
        download_url: "/file/3",
        size_bytes: 1,
      },
    ]);
    await act(async () => {
      const run = hook.result.current.d.download();
      await vi.advanceTimersByTimeAsync(20_000);
      await run;
    });
    expect(clicks).toEqual(["/file/1", "/file/2", "/file/3"]);
    expect(hook.result.current.queue).toHaveLength(1);
    expect(hook.result.current.queue[0]).toMatchObject({
      name: "3 arquivos",
      downloaded: 31,
      state: "done",
    });
  });

  it("se algum item falhou, avisa na tela (sem texto de 'concluído')", async () => {
    const hook = await analyzed();
    completeWith(
      [
        {
          kind: "video",
          filename: "a.mp4",
          download_url: "/file/1",
          size_bytes: 1,
        },
      ],
      [{ url: "x", error: "falhou" }],
    );
    await act(async () => {
      const run = hook.result.current.d.download();
      await vi.advanceTimersByTimeAsync(10_000);
      await run;
    });
    expect(hook.result.current.d.status.text).toBe("1 item(ns) falharam.");
    expect(hook.result.current.queue[0].state).toBe("done");
  });

  it("erro no stream: item fica na fila como erro, sem download, erro no banner", async () => {
    const hook = await analyzed();
    vi.mocked(api.streamDownload).mockImplementation(async (_fd, onMessage) => {
      await onMessage({ type: "error", error: "Falha X" } as never);
    });
    await act(async () => {
      await hook.result.current.d.download();
    });
    expect(hook.result.current.queue).toHaveLength(1);
    expect(hook.result.current.queue[0]).toMatchObject({
      state: "error",
      error: "Falha X",
    });
    expect(clicks).toEqual([]);
    expect(hook.result.current.d.status).toMatchObject({
      text: "Falha X",
      level: "error",
    });
    expect(hook.result.current.d.busy).toBe(false);
  });
});

describe("useDownloader: cancelar pelo X", () => {
  it("aborta a requisição, tira da fila, libera a tela e não mostra erro nem baixa nada", async () => {
    const hook = await analyzed();
    const wasAborted = hangingStream();
    await act(async () => {
      void hook.result.current.d.download();
    });
    expect(hook.result.current.queue).toHaveLength(1);

    await act(async () => {
      dismissQueueItem(hook.result.current.queue[0].id);
    });

    expect(wasAborted()).toBe(true);
    expect(hook.result.current.queue).toHaveLength(0);
    expect(hook.result.current.d.busy).toBe(false);
    expect(hook.result.current.d.downloadLabel).toBe("Baixar");
    expect(hook.result.current.d.status.text).toBe("");
    expect(clicks).toEqual([]);
  });

  it("depois de cancelar dá para baixar de novo", async () => {
    const hook = await analyzed();
    hangingStream();
    await act(async () => {
      void hook.result.current.d.download();
    });
    await act(async () => {
      dismissQueueItem(hook.result.current.queue[0].id);
    });
    completeWith(
      [
        {
          kind: "video",
          filename: "a.mp4",
          download_url: "/file/9",
          size_bytes: 5,
        },
      ],
      [],
      0,
    );
    await act(async () => {
      const run = hook.result.current.d.download();
      await vi.advanceTimersByTimeAsync(2000);
      await run;
    });
    expect(clicks).toEqual(["/file/9"]);
    expect(hook.result.current.queue).toHaveLength(1);
  });

  it("evento 'complete' que chega depois do cancelamento é ignorado (nada é baixado)", async () => {
    const hook = await analyzed();
    let late!: (m: unknown) => Promise<void>;
    vi.mocked(api.streamDownload).mockImplementation(
      (_fd, onMessage) =>
        new Promise<void>((resolve) => {
          late = async (m) => {
            await onMessage(m as never);
            resolve();
          };
        }),
    );
    await act(async () => {
      void hook.result.current.d.download();
    });
    await act(async () => {
      dismissQueueItem(hook.result.current.queue[0].id);
    });
    await act(async () => {
      await late({
        type: "complete",
        download_url: "/file/z",
        files: [
          {
            kind: "video",
            filename: "z.mp4",
            download_url: "/file/z",
            size_bytes: 1,
          },
        ],
      });
    });
    expect(clicks).toEqual([]);
    expect(hook.result.current.queue).toHaveLength(0);
  });
});
