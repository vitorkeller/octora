import { useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { buildLogText, DEFAULT_SUMMARY_TEXT, type DebugState } from "@/lib/debug";
import { KIND_LABEL } from "@/lib/format";
import { cn } from "@/lib/utils";

const ok = "font-semibold text-ok";
const err = "font-semibold text-destructive";
const info = "text-info";

function Sub({ children }: { children: React.ReactNode }) {
  return <div className="my-0.5 ml-2.5 border-l-2 border-border-strong pl-2.5 text-[12.5px] text-muted-foreground">{children}</div>;
}

function Lines({ items }: { items: string[] }) {
  return (
    <>
      {items.map((text, i) => (
        <span key={i}>
          {i > 0 && <br />}
          {text}
        </span>
      ))}
    </>
  );
}

function Row({ children }: { children: React.ReactNode }) {
  return <div>{children}</div>;
}

/** Resumo técnico do diagnóstico (porta fiel do console de debug anterior). */
export function DebugSummary({ state }: { state: DebugState }) {
  const s = state.summary;
  if (!state.started) return <>{DEFAULT_SUMMARY_TEXT}</>;

  const status = s.success ? <span className={ok}>OK</span> : s.error ? <span className={err}>Falha</span> : <span className={info}>Em andamento</span>;
  const hs = s.headers_sent || null;
  let refererLabel = s.has_custom_referer ? "Customizado" : "Padrão";
  if (hs?.referer_mode) refererLabel += ` (enviado: ${hs.referer_mode})`;
  const headersExtra = hs ? ` | Origin=${hs.origin ? "Sim" : "Não"}${hs.variant ? ` | Variante=${hs.variant}` : ""}` : "";

  const rows: React.ReactNode[] = [];
  rows.push(
    <Row key="stage">
      <strong>Etapa:</strong> {state.modeLabel} | <strong>Status:</strong> {status}
    </Row>,
    <Row key="profile">
      <strong>Perfil:</strong> {s.profile || "N/A"} ({s.host || "N/A"}) | <strong>Impersonate:</strong> {s.impersonate || "N/A"}
    </Row>,
    <Row key="headers">
      <strong>Cabeçalhos:</strong> Cookie={s.has_custom_cookie ? "Sim" : "Não"} | Referer={refererLabel}
      {headersExtra} | User-Agent={s.has_custom_user_agent ? "Customizado" : "Padrão"}
    </Row>,
  );

  const ci = s.cookie_info;
  if (ci?.provided) {
    const names = Array.isArray(ci.names) && ci.names.length ? ci.names.join(", ") : "nenhum";
    rows.push(
      <Row key="cookie">
        <strong>Cookie:</strong>{" "}
        <span className={ci.valid_pairs > 0 && ci.malformed === 0 ? ok : err}>
          pares válidos (nome=valor): {ci.valid_pairs}/{ci.pairs}
          {ci.malformed ? ` · malformados: ${ci.malformed}` : ""}
        </span>{" "}
        | nomes: {names} | cf_clearance: <span className={ci.has_cf_clearance ? ok : err}>{ci.has_cf_clearance ? "sim" : "não"}</span>
      </Row>,
    );
  }

  if (s.status_detail) {
    const httpOk = typeof s.http_status === "number" && s.http_status < 400;
    rows.push(
      <Row key="http">
        <strong>HTTP:</strong> <span className={httpOk ? ok : err}>{s.status_detail}</span>
        {typeof s.response_time_ms === "number" ? ` | ${s.response_time_ms} ms` : ""}
      </Row>,
    );
  }
  if (s.failure_label) {
    rows.push(
      <Row key="class">
        <strong>Classificação:</strong> <span className={err}>{s.failure_label}</span>
      </Row>,
    );
  }
  if (s.challenge) {
    const ch = s.challenge;
    rows.push(
      <Row key="challenge">
        <strong>Desafio detectado:</strong> tipo={ch.type || "desconhecido"} | Turnstile={ch.turnstile ? "sim" : "não"} | exige JavaScript=
        {ch.requires_js ? "sim" : "não"}
        {ch.zone ? ` | zona=${ch.zone}` : ""}
      </Row>,
    );
  }
  if (s.domain_probe?.text) {
    const dp = s.domain_probe;
    rows.push(
      <Row key="probe">
        <strong>Sondagem do domínio:</strong> {dp.text}{" "}
        <span className={info}>
          (home={String(dp.home_status ?? "N/A")} · robots.txt={String(dp.robots_status ?? "N/A")})
        </span>
      </Row>,
    );
  }
  if (s.final_url) {
    rows.push(
      <Row key="final">
        <strong>URL final:</strong> {s.final_url}
      </Row>,
    );
  }
  if (s.block_hint_label) {
    rows.push(
      <Row key="hint">
        <strong>Indício na resposta:</strong> {s.block_hint_label}
        {s.response_title ? ` (título: “${s.response_title}”)` : ""}
      </Row>,
    );
  }
  const respHeaders = Object.entries(s.response_headers || {}).map(([k, v]) => `${k}=${v}`);
  if (respHeaders.length > 0) {
    rows.push(
      <Row key="resp">
        <strong>Resposta:</strong> {respHeaders.join("; ")}
      </Row>,
    );
  }

  rows.push(
    <Row key="extractor">
      <strong>Extrator:</strong> {s.extractor || "N/A"}
      {typeof s.formats_count === "number" && (
        <>
          {" "}
          | <strong>Formatos:</strong> {s.formats_count}
        </>
      )}
    </Row>,
    <Row key="title">
      <strong>Título:</strong> {s.title || "N/A"}
    </Row>,
  );

  if (typeof s.video_count === "number" && s.video_occurrences) {
    const dups = s.video_duplicates || 0;
    rows.push(
      <Row key="videos">
        <strong>Vídeos:</strong> <span className={s.video_count > 1 ? ok : info}>{s.video_count} único(s)</span> | ocorrências na página=
        {s.video_occurrences}
        {dups ? ` | repetidos ignorados=${dups}` : ""}
      </Row>,
    );
  }
  if (typeof s.images_count === "number" && typeof s.video_occurrences === "number") {
    const samples = s.image_samples || [];
    rows.push(
      <Row key="images">
        <strong>Imagens encontradas:</strong> {s.images_count}
        {samples.length > 0 && (
          <Sub>
            <Lines items={[...samples, ...(s.images_count > samples.length ? ["…"] : [])]} />
          </Sub>
        )}
      </Row>,
    );
  }
  if (typeof s.pages_count === "number") {
    rows.push(
      <Row key="inspect">
        <strong>Inspeção:</strong> páginas={s.pages_count} | candidatos={s.candidates_count || 0} | manifestos={s.manifest_count || 0} |
        mídias={s.media_urls_count || 0} | iframes/embeds={s.iframes_count || 0} | sondagens={s.probes_count || 0}
      </Row>,
    );
  }
  if (Array.isArray(s.attempts) && s.attempts.length > 0) {
    const items = s.attempts.map((a, i) => {
      const result = a.status ? `HTTP ${a.status}` : `sem resposta (${a.network_kind || "erro"})`;
      const time = typeof a.elapsed_ms === "number" ? ` · ${a.elapsed_ms} ms` : "";
      return `${i + 1}. [${a.tipo}] ${a.label} → ${result}${time} · Referer: ${a.referer_mode || "N/A"} · Origin: ${a.origin ? "sim" : "não"} · Cookie: ${a.cookie ? "sim" : "não"}`;
    });
    rows.push(
      <Row key="attempts">
        <strong>Tentativas HTTP ({s.attempts.length}):</strong>
        <Sub>
          <Lines items={items} />
        </Sub>
      </Row>,
    );
  }
  if (Array.isArray(s.secondary_failures) && s.secondary_failures.length > 0) {
    const items = s.secondary_failures.map(
      (f) => `${f.kind || "fonte"}: ${f.url || ""} → ${f.status ? `HTTP ${f.status}` : f.network_kind || "falha"}`,
    );
    rows.push(
      <Row key="secondary">
        <strong>Falhas em embed/manifesto/segmento:</strong>
        <Sub>
          <Lines items={items} />
        </Sub>
      </Row>,
    );
  }
  if (typeof s.manifest_count === "number" && s.manifest_count > 0) {
    rows.push(
      <Row key="manifests">
        <strong>Manifestos:</strong> {s.manifest_count} (HLS: {s.hls_manifest_count || 0} | DASH: {s.dash_manifest_count || 0} | Variantes:{" "}
        {s.playlist_variant_count || 0} | Segmentos: {s.segment_count || 0})
      </Row>,
    );
  }
  if (Array.isArray(s.qualities)) {
    rows.push(
      <Row key="qualities">
        {s.qualities.length === 0 ? (
          <span className={err}>Qualidades extraídas: Nenhuma qualidade extraída do site.</span>
        ) : (
          <>
            <span className={ok}>Qualidades extraídas ({s.qualities.length}):</span> {s.qualities.map((q) => q.label).join(" | ")}
          </>
        )}
      </Row>,
    );
  }
  const resolved = s.resolved_url || s.source_url;
  if (resolved) {
    rows.push(
      <Row key="resolved">
        <strong>Fonte resolvida/tentada:</strong> {resolved} <span className={info}>({s.source_kind || "fonte"})</span>
      </Row>,
    );
  }
  if (s.work_dir) {
    rows.push(
      <Row key="workdir">
        <strong>Área temporária (apagada após o envio):</strong> {s.work_dir}
      </Row>,
    );
  }
  if (Array.isArray(s.files) && s.files.length > 0) {
    const items = s.files.map((f) => `${KIND_LABEL[f.kind || ""] || "arquivo"}: ${f.filename} (${f.size_bytes || 0} bytes)`);
    rows.push(
      <Row key="files">
        <strong>
          Arquivos entregues ({s.video_count || 0} vídeo(s), {s.subtitle_count || 0} legenda(s), {s.image_count || 0} imagem(ns)):
        </strong>
        <Sub>
          <Lines items={items} />
        </Sub>
      </Row>,
    );
  } else if (s.final_path) {
    rows.push(
      <Row key="final-path">
        <strong>Arquivo processado:</strong> {s.final_path} ({s.size_bytes || 0} bytes)
      </Row>,
    );
  }
  if (Array.isArray(s.failed_files) && s.failed_files.length > 0) {
    rows.push(
      <Row key="failed">
        <strong>Itens com falha:</strong>
        <Sub>
          <Lines items={s.failed_files.map((f) => `${f.source || "item"} → ${f.error || "falhou"}`)} />
        </Sub>
      </Row>,
    );
  }
  if (state.notice) {
    const cls = state.noticeLevel === "error" ? err : state.noticeLevel === "ok" ? ok : info;
    rows.push(
      <div key="notice" className="mt-1">
        <span className={cls}>{state.notice}</span>
      </div>,
    );
  }
  if (s.error) {
    rows.push(
      <div key="error" className={cn("mt-1", err)}>
        Erro: {s.error}
      </div>,
    );
  }
  if (s.diagnostic) {
    rows.push(
      <div key="diag" className="mt-1">
        <strong>Diagnóstico:</strong> {s.diagnostic}
      </div>,
    );
  }
  return <>{rows}</>;
}

const chipVariant = { "": "default", ok: "ok", warn: "warn", err: "destructive" } as const;

/** Painel do modo debug (Configurações → Avançado), exibido logo abaixo do campo do link. */
export function DebugPanel({ state }: { state: DebugState }) {
  const summaryRef = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState(false);
  const log = buildLogText(state.summary, state.lines);
  const logRef = useRef<HTMLPreElement>(null);

  // Mantém o log rolado até o fim enquanto novas linhas chegam.
  const setLogRef = (node: HTMLPreElement | null) => {
    logRef.current = node;
    if (node) node.scrollTop = node.scrollHeight;
  };

  async function copy() {
    try {
      await navigator.clipboard.writeText(`RESUMO:\n${summaryRef.current?.innerText ?? ""}\n\nLOG:\n${log}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* sem permissão para copiar */
    }
  }

  return (
    <section
      id="debugPanel"
      aria-label="Informações técnicas (modo debug)"
      className="flex flex-col gap-2.5 rounded-xl border bg-card p-4 font-mono"
    >
      <div className="flex items-center gap-2.5">
        <span className="mr-auto font-bold">debug</span>
        <Badge variant={chipVariant[state.chip.level]} id="debugChip">
          {state.chip.text}
        </Badge>
        <Button type="button" variant="pill" size="sm" onClick={copy} id="copyDebugBtn" className="font-mono">
          {copied ? <Check /> : <Copy />}
          {copied ? "Copiado!" : "Copiar log"}
        </Button>
      </div>
      <div ref={summaryRef} id="debugSummary" className="text-[13px] leading-[1.7] [overflow-wrap:anywhere]">
        <DebugSummary state={state} />
      </div>
      <pre
        ref={setLogRef}
        id="debugLog"
        className="m-0 max-h-80 overflow-auto rounded-lg border border-border bg-black p-3 text-xs leading-normal whitespace-pre-wrap text-[#d8d8d8] [overflow-wrap:anywhere]"
      >
        {log}
      </pre>
    </section>
  );
}
