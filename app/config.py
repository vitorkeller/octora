"""Configuração central: caminhos, limites e constantes da aplicação."""

import os
import re
import tempfile
from pathlib import Path

# --- Caminhos -----------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
# Interface React (build do Vite em frontend/ → app/web). Pode ser trocada pela variável WEB_DIR.
WEB_DIR = Path(os.environ.get("WEB_DIR") or BASE_DIR / "web")

# Área de trabalho TEMPORÁRIA. O projeto não guarda arquivos de forma permanente:
# tudo o que é baixado vive aqui só até ser entregue ao navegador (ou expirar) e é apagado em seguida.
# Pode ser alterada pela variável de ambiente WORK_DIR (por padrão, a pasta temporária do sistema).
WORK_DIR = os.environ.get("WORK_DIR") or os.path.join(tempfile.gettempdir(), "octora")
READY_DIR = os.path.join(WORK_DIR, "ready")  # arquivos prontos aguardando o download pelo navegador
COOKIE_DIR = os.path.join(WORK_DIR, "cookies")  # cookies temporários (0600), apagados ao fim de cada pedido
READY_TTL_SECONDS = 1800  # tempo máximo que um arquivo pronto fica disponível


def ensure_work_dirs() -> None:
    """Cria a área de trabalho temporária (chamada na inicialização da aplicação)."""
    for folder in (WORK_DIR, READY_DIR):
        os.makedirs(folder, exist_ok=True)
    os.makedirs(COOKIE_DIR, mode=0o700, exist_ok=True)


DEFAULT_FORMAT = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"


DIRECT_MEDIA_EXTS = (".mp4", ".webm", ".mkv", ".mov", ".m3u8", ".mpd", ".m4v")


MEDIA_EXTENSIONS = DIRECT_MEDIA_EXTS + (".m4a", ".mp3", ".aac", ".ts", ".m4s")


MAX_INSPECT_PAGES = 6


MAX_INSPECT_DEPTH = 2


MAX_MANIFEST_PROBES = 20


MAX_MANIFEST_BYTES = 256 * 1024


MAX_PLAYER_PAGE_BYTES = 6 * 1024 * 1024


# Diagnóstico HTTP / variações de cabeçalhos
BLOCK_STATUSES = (401, 403)


HTTP_NON_FORMAT_STATUSES = (401, 403, 404, 410, 429)  # erros que não dependem do formato escolhido


MAX_HEADER_VARIANTS = 5


HEADER_VARIANT_DELAY_SECONDS = 0.4


MAX_RECORDED_ATTEMPTS = 40


MAX_ERROR_BODY_BYTES = 16384  # corpo lido em respostas de erro, só para identificar desafios/bloqueios


# Vários vídeos / imagens na mesma página
MAX_MULTI_VIDEOS = 100  # limite de vídeos baixados por pedido (páginas/álbuns/playlists)


MAX_IMAGES = 200  # limite de imagens por página


MAX_IMAGE_BYTES = 40 * 1024 * 1024  # limite por imagem


MIN_IMAGE_SIDE_PX = 300  # imagens com dimensões declaradas menores que isso são ignoradas (ícones etc.)


IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp")


OUTPUT_MEDIA_EXTENSIONS = (
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".m4v",
    ".avi",
    ".flv",
    ".ts",
    ".mp3",
    ".m4a",
    ".aac",
    ".ogg",
    ".opus",
    ".wav",
)


IGNORED_OUTPUT_EXTENSIONS = (".part", ".ytdl", ".temp", ".tmp", ".json", ".description", ".vtt", ".srt")


IMAGE_JUNK_RE = re.compile(
    r"(favicon|sprite|logo|avatar|emoji|/icons?/|[-_/]icon[-_.]|placeholder|blank\.|pixel|spacer|loading\.|/ads?/|banner)",
    re.IGNORECASE,
)


SENSITIVE_QUERY_KEY_RE = re.compile(
    r"(token|sig|signature|key|auth|pass|pwd|secret|session|sid|jwt|cred|hmac|policy|access)",
    re.IGNORECASE,
)


RESPONSE_HEADER_WHITELIST = (
    "content-type",
    "content-length",
    "server",
    "www-authenticate",
    "retry-after",
    "location",
    "via",
    "x-cache",
    "x-powered-by",
    "x-frame-options",
)


RESPONSE_HEADER_PREFIXES = ("cf-", "x-sucuri", "x-datadome", "x-ddg", "x-akamai")


# --- Limites operacionais e segurança (Item F) ---
MAX_CONCURRENT_DOWNLOADS = 3


MAX_DOWNLOAD_BYTES = 6 * 1024 * 1024 * 1024  # 6 GiB por arquivo no yt-dlp


MAX_VIDEO_DURATION_SECONDS = 4 * 3600  # 4 horas


MAX_WORK_DIR_BYTES = 10 * 1024 * 1024 * 1024  # 10 GiB totais em WORK_DIR


RATE_LIMIT_MAX_REQUESTS = 20


RATE_LIMIT_WINDOW_SECONDS = 60

# Confiar no cabeçalho X-Forwarded-For para identificar o IP do cliente (rate limit).
# Ligue SOMENTE atrás de UM proxy reverso confiável (Caddy, nginx...): sem proxy, qualquer cliente poderia
# forjar o cabeçalho e escapar do limite por IP.
TRUST_PROXY_HEADERS = os.environ.get("TRUST_PROXY_HEADERS", "").strip().lower() in ("1", "true", "yes", "on")
