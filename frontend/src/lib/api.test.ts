import { describeHttpError, streamDownload } from "./api";

function sseResponse(chunks: string[], init: ResponseInit = {}) {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(enc.encode(c)));
      controller.close();
    },
  });
  return new Response(body, { status: 200, ...init });
}

afterEach(() => vi.unstubAllGlobals());

describe("describeHttpError", () => {
  it("usa o `detail` textual do FastAPI", () => {
    expect(describeHttpError(429, '{"detail":"Muitas requisições"}')).toBe(
      "Muitas requisições",
    );
  });

  it("junta as mensagens de um erro de validação (422)", () => {
    const body = JSON.stringify({
      detail: [{ msg: "campo obrigatório" }, { loc: ["x"] }],
    });
    expect(describeHttpError(422, body)).toBe(
      "campo obrigatório; valor inválido",
    );
  });

  it("cai no texto bruto (ex.: página do proxy) ou só no status", () => {
    expect(describeHttpError(502, "<h1>Bad Gateway</h1>")).toBe(
      "Erro HTTP 502: <h1>Bad Gateway</h1>",
    );
    expect(describeHttpError(500, "")).toBe("Erro HTTP 500");
  });
});

describe("streamDownload", () => {
  it("remonta eventos SSE partidos entre pedaços da rede", async () => {
    const full =
      'data: {"type":"log","message":"a"}\n\ndata: {"type":"eof"}\n\n';
    const cut = 17; // no meio do primeiro evento
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(sseResponse([full.slice(0, cut), full.slice(cut)])),
    );
    const seen: string[] = [];
    await streamDownload(new FormData(), (m) => {
      seen.push(String(m.type));
    });
    expect(seen).toEqual(["log", "eof"]);
  });

  it("ignora comentários/keep-alive", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(sseResponse([': ping\n\ndata: {"type":"eof"}\n\n'])),
    );
    const seen: string[] = [];
    await streamDownload(new FormData(), (m) => {
      seen.push(String(m.type));
    });
    expect(seen).toEqual(["eof"]);
  });

  it("lança o erro legível quando o servidor responde com HTTP de erro", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response('{"detail":"Servidor ocupado"}', { status: 429 }),
        ),
    );
    await expect(streamDownload(new FormData(), () => {})).rejects.toThrow(
      "Servidor ocupado",
    );
  });
});
