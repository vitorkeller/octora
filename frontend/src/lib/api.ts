/* Comunicação com o backend FastAPI: /debug (análise) e /download-stream (SSE). */

import type { Choices, DebugResponse, Settings, StreamMessage } from "./types";

export function buildFormData(
  url: string,
  settings: Settings,
  extra: Partial<Choices> = {},
): FormData {
  const fd = new FormData();
  fd.append("url", url);
  fd.append("selected_format", extra.selectedFormat || "");
  fd.append("custom_referer", settings.referer);
  fd.append("custom_cookie", settings.cookie);
  fd.append("custom_user_agent", settings.userAgent);
  fd.append("use_impersonate", settings.impersonate ? "true" : "false");
  fd.append("impersonate_client", settings.impersonateClient);
  fd.append("fast_mode", settings.fastMode ? "true" : "false");
  fd.append("use_aria2", settings.aria2 ? "true" : "false");
  fd.append("filename_style", settings.filenameStyle);
  fd.append("mute", extra.mute ? "true" : "false");
  fd.append("download_images", extra.images ? "true" : "false");
  fd.append("subtitle_lang", extra.subtitle ? extra.subtitle.lang : "");
  fd.append("subtitle_auto", extra.subtitle?.auto ? "true" : "false");
  return fd;
}

/** Analisa o link (sem baixar). Retorna o JSON do backend. */
export async function analyzeUrl(formData: FormData): Promise<DebugResponse> {
  const response = await fetch("/debug", { method: "POST", body: formData });
  const rawText = await response.text();
  try {
    return JSON.parse(rawText) as DebugResponse;
  } catch {
    throw new Error(
      `Resposta não-JSON (HTTP ${response.status}): ${rawText.slice(0, 1000)}`,
    );
  }
}

/** Interpreta um trecho SSE ("data: {...}") e devolve a mensagem, ou null se não houver dados. */
export function parseSseEvent(part: string): StreamMessage | null {
  const dataLines = part
    .split("\n")
    .filter((line) => line.startsWith("data: "))
    .map((line) => line.slice(6));
  if (dataLines.length === 0) return null;
  return JSON.parse(dataLines.join("\n")) as StreamMessage;
}

/** Texto legível para uma resposta de erro do backend: usa o campo `detail` do FastAPI quando existir. */
export function describeHttpError(status: number, body: string): string {
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      // Erro de validação (422): lista de { msg, loc }.
      return detail
        .map((d) => (d as { msg?: string }).msg ?? "valor inválido")
        .join("; ");
    }
  } catch {
    /* não era JSON (ex.: página de erro do proxy): cai no texto bruto */
  }
  const text = body.trim().slice(0, 300);
  return text ? `Erro HTTP ${status}: ${text}` : `Erro HTTP ${status}`;
}

/** Executa o download e chama onMessage(msg) para cada evento SSE recebido. */
export async function streamDownload(
  formData: FormData,
  onMessage: (msg: StreamMessage) => void | Promise<void>,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch("/download-stream", {
    method: "POST",
    body: formData,
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(describeHttpError(response.status, await response.text()));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      const msg = parseSseEvent(part);
      if (msg) await onMessage(msg);
    }
  }
}
