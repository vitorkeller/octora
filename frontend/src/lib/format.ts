import type { OutputFile } from "./types";

export const KIND_LABEL: Record<string, string> = { image: "imagem", subtitle: "legenda", video: "vídeo" };

export function formatBytes(bytes: unknown): string {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function countByKind(files: OutputFile[], kind: string): number {
  return files.filter((f) => (f.kind || "video") === kind).length;
}

/** Normaliza o texto colado: aceita http(s)://… ou domínio sem protocolo; devolve null se não for um link. */
export function normalizeUrl(raw: string): string | null {
  const text = (raw || "").trim();
  if (/^https?:\/\/\S+$/i.test(text)) return text;
  if (/^[\w-]+(\.[\w-]+)+([/?#]\S*)?$/.test(text)) return `https://${text}`;
  return null;
}

export function languageLabel(code: string, auto: boolean): string {
  const base = code.replace(/-orig$/, "");
  let name = base;
  try {
    name = new Intl.DisplayNames(["pt-BR"], { type: "language" }).of(base) || base;
  } catch {
    /* navegador sem Intl.DisplayNames: usa o código */
  }
  name = name.charAt(0).toUpperCase() + name.slice(1);
  return `${name} (${base})${auto ? " — automática" : ""}`;
}

/** Resumo em texto dos arquivos entregues, ex.: "2 vídeos + 1 legenda". */
export function describeCounts(files: OutputFile[]): string {
  const parts: string[] = [];
  for (const [kind, one, many] of [
    ["video", "vídeo", "vídeos"],
    ["subtitle", "legenda", "legendas"],
    ["image", "imagem", "imagens"],
  ] as const) {
    const n = countByKind(files, kind);
    if (n) parts.push(`${n} ${n === 1 ? one : many}`);
  }
  return parts.join(" + ") || "0 arquivos";
}
