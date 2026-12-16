/* Console técnico (modo debug): estado do resumo do diagnóstico e do log em tempo real. */

import { useCallback, useRef, useState } from "react";

import type { Quality, Summary } from "./types";

export type NoticeLevel = "info" | "ok" | "error";
export type ChipLevel = "" | "ok" | "warn" | "err";

export const DEFAULT_LOG = "// Nenhum comando executado ainda.";
export const DEFAULT_SUMMARY_TEXT = "Aguardando um link para analisar.";
const MAX_LINES = 400;

export interface DebugState {
  summary: Summary;
  modeLabel: string;
  notice: string;
  noticeLevel: NoticeLevel;
  lines: string[];
  chip: { text: string; level: ChipLevel };
  started: boolean;
}

const INITIAL: DebugState = {
  summary: {},
  modeLabel: "",
  notice: "",
  noticeLevel: "info",
  lines: [],
  chip: { text: "sem execução", level: "" },
  started: false,
};

/** Texto do log: comando equivalente, parâmetros enviados e saída em tempo real. */
export function buildLogText(summary: Summary, lines: string[]): string {
  if (lines.length === 0) return DEFAULT_LOG;
  const cmd = summary.cli_preview || "N/A";
  const cookieFlag = summary.has_custom_cookie ? "sim" : "não";
  const httpExtra =
    (summary.http_status ? `http_status: ${summary.http_status}\n` : "") +
    (summary.final_url ? `url_final: ${summary.final_url}\n` : "");
  return (
    `# Comando equivalente\n${cmd}\n\n` +
    `# Parâmetros enviados\nurl: ${summary.url || ""}\nperfil: ${summary.profile || "automático"}\n` +
    `impersonate: ${summary.impersonate || "N/A"}\ncookie_enviado: ${cookieFlag}\n` +
    `format: ${summary.format_selector || "automático"}\n${httpExtra}\n` +
    `# Saída e caminhos em tempo real\n${lines.join("\n")}`
  );
}

/**
 * Estado do console de debug. As ações atualizam um objeto em ref (para ler sempre o valor mais recente,
 * mesmo dentro de callbacks assíncronos) e publicam uma cópia no estado do React.
 */
export function useDebugConsole() {
  const data = useRef<DebugState>({ ...INITIAL, lines: [] });
  const [state, setState] = useState<DebugState>(data.current);

  const publish = useCallback(() => setState({ ...data.current }), []);

  const reset = useCallback(() => {
    data.current = { ...INITIAL, lines: [] };
    publish();
  }, [publish]);

  /** Começa uma nova execução: zera o log e define o resumo inicial. */
  const startRun = useCallback(
    (base: Summary) => {
      data.current = { ...data.current, lines: [], notice: "", summary: { ...base }, started: true };
      publish();
    },
    [publish],
  );

  const setChip = useCallback(
    (text: string, level: ChipLevel = "") => {
      data.current = { ...data.current, chip: { text, level } };
      publish();
    },
    [publish],
  );

  const appendLogLine = useCallback(
    (line: string) => {
      if (!line) return;
      let lines = [...data.current.lines, line];
      if (lines.length > MAX_LINES) lines = lines.slice(-MAX_LINES);
      data.current = { ...data.current, lines };
      publish();
    },
    [publish],
  );

  const renderSummary = useCallback(
    (modeLabel: string, s: Summary | undefined, notice: string | null = null, level: NoticeLevel = "info", qualities: Quality[] | null = null) => {
      const summary: Summary = { ...data.current.summary, ...(s || {}) };
      if (Array.isArray(qualities)) summary.qualities = qualities;
      data.current = {
        ...data.current,
        summary,
        modeLabel,
        notice: notice !== null ? notice : data.current.notice,
        noticeLevel: level,
      };
      publish();
    },
    [publish],
  );

  const getSummary = useCallback(() => data.current.summary, []);

  return { state, reset, startRun, setChip, appendLogLine, renderSummary, getSummary };
}
