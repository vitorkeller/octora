/* Estado e fluxo da tela inicial: colar o link → análise (/debug) → opções → download (/download-stream).
   Porta fiel do fluxo anterior; o processamento continua 100% no backend FastAPI. */

import { useCallback, useRef, useState } from "react";

import { analyzeUrl, buildFormData, streamDownload } from "@/lib/api";
import { useDebugConsole } from "@/lib/debug";
import { countByKind, normalizeUrl } from "@/lib/format";
import { getSettings } from "@/lib/settings";
import {
  addQueueItem,
  finishQueueItem,
  removeQueueItem,
  updateQueueItem,
} from "@/lib/queue";
import type {
  Analysis,
  Choices,
  FailedItem,
  OutputFile,
  Summary,
} from "@/lib/types";

export type StatusLevel = "info" | "ok" | "error";
export interface Status {
  text: string;
  level: StatusLevel;
  hint: string;
}
export type AudioChoice = "with" | "mute";

export const DEBUG_HINT =
  "Ative o modo debug em Configurações → Avançados para ver o diagnóstico completo.";
const NO_STATUS: Status = { text: "", level: "info", hint: "" };

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Dispara o download de cada arquivo pelo navegador, com uma pausa entre eles. */
export async function triggerDownloads(files: OutputFile[]) {
  for (let i = 0; i < files.length; i++) {
    const a = document.createElement("a");
    a.href = files[i].download_url;
    a.download = files[i].filename || "";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (i < files.length - 1) await sleep(900);
  }
}

function baseSummary(url: string, selector = ""): Summary {
  const s = getSettings();
  return {
    url,
    format_selector: selector || "automático",
    has_custom_cookie: Boolean(s.cookie),
    has_custom_referer: Boolean(s.referer),
    has_custom_user_agent: Boolean(s.userAgent),
  };
}

export function useDownloader() {
  const debug = useDebugConsole();

  const [url, setUrl] = useState("");
  const [urlHint, setUrlHint] = useState("");
  const [busy, setBusyState] = useState(false);
  const [status, setStatusState] = useState<Status>(NO_STATUS);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [files, setFiles] = useState<OutputFile[]>([]);
  const [failed, setFailed] = useState<FailedItem[]>([]);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);

  // Escolhas das opções
  const [tier, setTier] = useState("");
  const [audio, setAudio] = useState<AudioChoice>("with");
  const [subsOn, setSubsOn] = useState(false);
  const [subsLang, setSubsLang] = useState("");
  const [imagesOn, setImagesOn] = useState(false);

  const busyRef = useRef(false);
  const runId = useRef(0);
  const analyzedUrl = useRef("");
  const filesRef = useRef<OutputFile[]>([]);

  const setBusy = (value: boolean) => {
    busyRef.current = value;
    setBusyState(value);
  };
  const setStatus = (text: string, level: StatusLevel = "info", hint = "") =>
    setStatusState(text ? { text, level, hint } : NO_STATUS);

  const clearResults = () => {
    filesRef.current = [];
    setFiles([]);
    setFailed([]);
  };

  const clearAnalysis = () => {
    analyzedUrl.current = "";
    setAnalysis(null);
    clearResults();
  };

  const resetAll = useCallback(() => {
    if (busyRef.current) return;
    runId.current += 1;
    setUrl("");
    setUrlHint("");
    clearAnalysis();
    setStatus("");
    debug.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debug.reset]);

  const onUrlChange = (value: string) => {
    setUrl(value);
    if (status.level === "error" && status.text) setStatus("");
    if (analyzedUrl.current && value.trim() !== analyzedUrl.current) {
      clearAnalysis();
      setStatus("");
    }
  };

  /* ---------- Análise (colar o link) ---------- */

  const analyze = async (raw?: string) => {
    if (busyRef.current) return;
    const normalized = normalizeUrl(raw ?? url);
    if (!normalized) {
      setStatus(
        "Cole um link válido, começando com http:// ou https://.",
        "error",
      );
      return;
    }
    setUrl(normalized);
    setUrlHint("");

    const myRun = ++runId.current;
    clearAnalysis();
    setBusy(true);
    debug.startRun(baseSummary(normalized));
    debug.renderSummary(
      "Debug (sem download)",
      {},
      "Executando diagnóstico e verificando qualidades extraídas...",
      "info",
    );
    debug.setChip("executando");
    debug.appendLogLine(`> POST /debug | url=${normalized}`);

    try {
      const data = await analyzeUrl(buildFormData(normalized, getSettings()));
      if (myRun !== runId.current) return;

      const summary = data.summary || {};
      const qualities = Array.isArray(data.qualities) ? data.qualities : [];
      const videos = Number(summary.video_count) || 0;
      const notice = summary.success
        ? videos > 1
          ? `Análise concluída: ${videos} vídeos únicos.`
          : `Análise concluída (${qualities.length} formatos extraídos).`
        : summary.error ||
          data.detail ||
          "Não foi possível analisar este link.";

      debug.renderSummary(
        "Debug (sem download)",
        summary,
        notice,
        summary.success ? "ok" : "error",
        qualities,
      );
      (data.logs || "").split("\n").forEach(debug.appendLogLine);
      debug.setChip(
        summary.success ? "ok" : "falha",
        summary.success ? "ok" : "err",
      );

      if (summary.success) {
        analyzedUrl.current = normalized;
        setStatus("");
        const subtitles = Array.isArray(data.subtitles) ? data.subtitles : [];
        const next: Analysis = {
          title: summary.title,
          videos,
          duplicates: Number(summary.video_duplicates) || 0,
          images: Number(summary.images_count) || 0,
          tiers: Array.isArray(data.tiers) ? data.tiers : [],
          defaultTier: data.default_tier,
          subtitles,
        };
        setAnalysis(next);
        setTier(
          next.defaultTier &&
            next.tiers.some((t) => t.label === next.defaultTier)
            ? next.defaultTier
            : "",
        );
        setAudio("with");
        setSubsOn(false);
        const preferred = (navigator.language || "pt")
          .split("-")[0]
          .toLowerCase();
        const match =
          subtitles.find((s) => s.lang.toLowerCase().startsWith(preferred)) ||
          subtitles[0];
        setSubsLang(match ? match.lang : "");
        setImagesOn(false);
      } else {
        setStatus(notice, "error", DEBUG_HINT);
      }
    } catch (err) {
      if (myRun !== runId.current) return;
      const message = err instanceof Error ? err.message : String(err);
      debug.appendLogLine(`[CLIENT_ERROR] ${message}`);
      debug.renderSummary(
        "Debug (sem download)",
        { url: normalized, error: message },
        `Erro ao chamar /debug: ${message}`,
        "error",
        [],
      );
      debug.setChip("falha", "err");
      setStatus(`Erro ao analisar o link: ${message}`, "error", DEBUG_HINT);
    } finally {
      if (myRun === runId.current) setBusy(false);
    }
  };

  const pasteFromClipboard = async () => {
    try {
      const text = await navigator.clipboard.readText();
      setUrl(text.trim());
      void analyze(text.trim());
    } catch {
      setUrlHint(
        "Permita o acesso à área de transferência ou cole o link com Ctrl+V.",
      );
    }
  };

  /* ---------- Escolhas atuais, prontas para o backend ---------- */

  const getChoices = (): Choices => {
    const t = analysis?.tiers.find((x) => x.label === tier);
    const mute = audio === "mute";
    const subtitle =
      analysis && analysis.subtitles.length > 0 && subsOn && subsLang
        ? {
            lang: subsLang,
            auto:
              analysis.subtitles.find((s) => s.lang === subsLang)?.auto ??
              false,
          }
        : null;
    return {
      selectedFormat: t
        ? mute
          ? t.selector_mute || t.selector
          : t.selector
        : "",
      tier: t ? t.label : "",
      mute,
      subtitle,
      images: Boolean(analysis && analysis.images > 0 && imagesOn),
    };
  };

  /* ---------- Download ---------- */

  const download = async () => {
    if (busyRef.current || !analyzedUrl.current) return;
    const target = analyzedUrl.current;
    const choices = getChoices();

    const myRun = ++runId.current;
    const controller = new AbortController();
    let cancelled = false;
    const cancel = () => {
      cancelled = true;
      controller.abort();
      removeQueueItem(queueId);
    };
    const queueId = addQueueItem({
      name: analysis?.title || "Download",
      cancel,
    });

    setBusy(true);
    clearResults();
    setStatus("");
    debug.startRun(baseSummary(target, choices.selectedFormat));
    debug.renderSummary(
      "Download ao vivo",
      {},
      "Conectando ao stream de execução...",
      "info",
    );
    debug.setChip("executando");
    setBusyLabel("Processando…");
    debug.appendLogLine(
      `> POST /download-stream | url=${target} | qualidade=${choices.tier || "automática"}`,
    );

    let finishedOk = false;
    let currentQueueName = "";

    try {
      await streamDownload(
        buildFormData(target, getSettings(), choices),
        async (msg) => {
          if (cancelled) return;
          if (msg.summary) debug.renderSummary("Download ao vivo", msg.summary);

          if (msg.type === "progress") {
            const changedFile = Boolean(
              currentQueueName &&
              msg.filename &&
              msg.filename !== currentQueueName,
            );
            if (msg.filename) {
              currentQueueName = msg.filename;
            }
            const nextName = currentQueueName || "Download";
            updateQueueItem(queueId, {
              name: nextName,
              downloaded: changedFile ? 0 : Number(msg.downloaded_bytes) || 0,
              total: msg.total_bytes ? Number(msg.total_bytes) : null,
            });
          }

          if (msg.line) {
            debug.appendLogLine(msg.line);
            debug.renderSummary(
              "Download ao vivo",
              msg.summary || {},
              msg.line,
              "info",
            );
          }
          if (msg.type === "error")
            throw new Error(msg.error || "Falha durante o download.");

          if (msg.type === "complete" && msg.download_url) {
            const delivered: OutputFile[] =
              Array.isArray(msg.files) && msg.files.length
                ? msg.files
                : [
                    {
                      kind: "video",
                      filename: msg.filename || "video.mp4",
                      download_url: msg.download_url,
                      size_bytes: 0,
                    },
                  ];
            finishedOk = true;
            const videos = countByKind(delivered, "video");
            const subs = countByKind(delivered, "subtitle");
            const images = countByKind(delivered, "image");
            const text =
              delivered.length === 1
                ? `Download concluído (${delivered[0].filename}).`
                : `Download concluído: ${videos} vídeo(s)${subs ? `, ${subs} legenda(s)` : ""}${images ? ` e ${images} imagem(ns)` : ""}.`;
            const failedItems = Array.isArray(msg.failed) ? msg.failed : [];
            const failedCount = failedItems.length;
            debug.renderSummary("Download ao vivo", msg.summary, text, "ok");
            setStatus(
              failedCount ? `${failedCount} item(ns) falharam.` : "",
              "info",
              failedCount ? DEBUG_HINT : "",
            );
            debug.setChip(
              failedCount ? "parcial" : "ok",
              failedCount ? "warn" : "ok",
            );
            filesRef.current = delivered;
            setFiles(delivered);
            setFailed(failedItems);
            finishQueueItem(queueId, {
              name:
                delivered.length === 1
                  ? delivered[0].filename
                  : `${delivered.length} arquivos`,
              size: delivered.reduce((sum, f) => sum + (f.size_bytes || 0), 0),
            });
            await triggerDownloads(delivered);
          }
        },
        controller.signal,
      );
      if (cancelled) return;
      if (!finishedOk && !debug.getSummary().error)
        throw new Error("Conexão encerrada antes da conclusão do download.");
    } catch (err) {
      if (cancelled) {
        debug.appendLogLine("[CANCEL] Download cancelado pelo usuário.");
        debug.renderSummary(
          "Download ao vivo",
          {},
          "Download cancelado.",
          "info",
        );
        debug.setChip("cancelado", "warn");
        setStatus("");
      } else {
        const message = err instanceof Error ? err.message : String(err);
        updateQueueItem(queueId, { state: "error", error: message });
        debug.appendLogLine(`[ERROR] ${message}`);
        debug.renderSummary(
          "Download ao vivo",
          { error: message },
          message,
          "error",
        );
        setStatus(message, "error", DEBUG_HINT);
        debug.setChip("falha", "err");
      }
    } finally {
      if (myRun === runId.current) {
        setBusy(false);
        setBusyLabel(null);
      }
    }
  };

  const downloadAll = async () => {
    if (!filesRef.current.length || busyRef.current) return;
    await triggerDownloads(filesRef.current);
  };

  const idleLabel =
    analysis && analysis.videos > 1
      ? `Baixar ${analysis.videos} vídeos`
      : "Baixar";

  return {
    debug,
    url,
    urlHint,
    busy,
    status,
    analysis,
    files,
    failed,
    downloadLabel: busyLabel ?? idleLabel,
    tier,
    audio,
    subsOn,
    subsLang,
    imagesOn,
    setTier,
    setAudio,
    setSubsOn,
    setSubsLang,
    setImagesOn,
    onUrlChange,
    analyze,
    pasteFromClipboard,
    resetAll,
    download,
    downloadAll,
  };
}

export type Downloader = ReturnType<typeof useDownloader>;
