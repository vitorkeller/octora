/** Tipos dos dados trocados com o backend FastAPI (rotas /debug e /download-stream). */

export type Theme = "auto" | "light" | "dark";
export type FilenameStyle = "classic" | "basic" | "pretty";
export type ImpersonateClient = "chrome" | "safari" | "firefox" | "edge";

export interface Settings {
  theme: Theme;
  remember: boolean;
  debug: boolean;
  impersonate: boolean;
  impersonateClient: ImpersonateClient;
  fastMode: boolean;
  aria2: boolean;
  filenameStyle: FilenameStyle;
  /** Somente sessão (sessionStorage): nunca vão para o armazenamento permanente. */
  referer: string;
  userAgent: string;
  cookie: string;
}

export interface Tier {
  label: string;
  height: number;
  available: boolean;
  exact: boolean;
  selector: string;
  selector_mute?: string;
}

export interface SubtitleOption {
  lang: string;
  auto: boolean;
}

export interface Quality {
  label: string;
  value?: string;
}

export interface OutputFile {
  kind?: "video" | "subtitle" | "image";
  filename?: string;
  download_url: string;
  size_bytes?: number;
}

export interface FailedItem {
  source?: string;
  error?: string;
}

export interface Attempt {
  tipo?: string;
  label?: string;
  status?: number | null;
  network_kind?: string;
  elapsed_ms?: number;
  referer_mode?: string;
  origin?: boolean;
  cookie?: boolean;
}

/** Resumo técnico devolvido pelo backend (todos os campos são opcionais). */
export interface Summary {
  url?: string;
  success?: boolean;
  error?: string;
  diagnostic?: string;
  title?: string;
  profile?: string;
  host?: string;
  impersonate?: string;
  extractor?: string;
  formats_count?: number;
  format_selector?: string;
  cli_preview?: string;
  has_custom_cookie?: boolean;
  has_custom_referer?: boolean;
  has_custom_user_agent?: boolean;
  headers_sent?: { referer_mode?: string; origin?: boolean; variant?: string } | null;
  cookie_info?: {
    provided?: boolean;
    names?: string[];
    valid_pairs: number;
    pairs: number;
    malformed: number;
    has_cf_clearance?: boolean;
  } | null;
  http_status?: number;
  status_detail?: string;
  response_time_ms?: number;
  failure_label?: string;
  challenge?: { type?: string; turnstile?: boolean; requires_js?: boolean; zone?: string } | null;
  domain_probe?: { text?: string; home_status?: string | number; robots_status?: string | number } | null;
  final_url?: string;
  block_hint_label?: string;
  response_title?: string;
  response_headers?: Record<string, string>;
  video_count?: number;
  video_occurrences?: number;
  video_duplicates?: number;
  images_count?: number;
  image_samples?: string[];
  pages_count?: number;
  candidates_count?: number;
  manifest_count?: number;
  media_urls_count?: number;
  iframes_count?: number;
  probes_count?: number;
  hls_manifest_count?: number;
  dash_manifest_count?: number;
  playlist_variant_count?: number;
  segment_count?: number;
  attempts?: Attempt[];
  secondary_failures?: { kind?: string; url?: string; status?: number; network_kind?: string }[];
  qualities?: Quality[];
  resolved_url?: string;
  source_url?: string;
  source_kind?: string;
  work_dir?: string;
  files?: OutputFile[];
  subtitle_count?: number;
  image_count?: number;
  final_path?: string;
  size_bytes?: number;
  failed_files?: FailedItem[];
}

export interface DebugResponse {
  summary?: Summary;
  qualities?: Quality[];
  tiers?: Tier[];
  default_tier?: string;
  subtitles?: SubtitleOption[];
  logs?: string;
  detail?: string;
}

export interface StreamMessage {
  type?: string;
  line?: string;
  summary?: Summary;
  error?: string;
  download_url?: string;
  filename?: string;
  files?: OutputFile[];
  failed?: FailedItem[];
  /** Evento "progress": bytes já baixados e total (null enquanto o servidor não sabe). */
  downloaded_bytes?: number;
  total_bytes?: number | null;
  index?: number;
}

/** Opções escolhidas na tela, prontas para enviar ao backend. */
export interface Choices {
  selectedFormat: string;
  tier: string;
  mute: boolean;
  subtitle: SubtitleOption | null;
  images: boolean;
}

/** Dados da mídia analisada, usados para montar o painel de opções. */
export interface Analysis {
  title?: string;
  videos: number;
  duplicates: number;
  images: number;
  tiers: Tier[];
  defaultTier?: string;
  subtitles: SubtitleOption[];
}
