"""Nomes dos arquivos entregues: estilos Classic, Basic e Pretty."""

import re
from urllib.parse import urlparse

from app.services.storage import safe_file_stem

FILENAME_STYLES = ("classic", "basic", "pretty")
DEFAULT_FILENAME_STYLE = "classic"


def normalize_filename_style(value: str | None) -> str:
    style = (value or "").strip().lower()
    return style if style in FILENAME_STYLES else DEFAULT_FILENAME_STYLE


def quality_tag(probe: dict | None, site: str = "") -> str:
    """Texto como '1080p, h264, youtube' a partir da validação do ffprobe (partes desconhecidas são omitidas)."""
    parts: list[str] = []
    resolution = (probe or {}).get("resolution") or ""
    match = re.match(r"^\d+x(\d+)$", resolution)
    if match:
        parts.append(f"{int(match.group(1))}p")
    vcodec = (probe or {}).get("vcodec")
    if vcodec and vcodec != "unknown":
        parts.append(str(vcodec))
    if site:
        parts.append(site)
    return ", ".join(parts)


GENERIC_EXTRACTORS = ("generic", "html5mediaembed")


def site_label(info: dict | None, url: str = "") -> str:
    """Nome curto do site: o extrator (exceto os genéricos) ou o domínio sem 'www.'."""
    extractor = str((info or {}).get("extractor_key") or "")
    if extractor and extractor.lower() not in GENERIC_EXTRACTORS:
        return safe_file_stem(extractor.lower(), fallback="", max_len=30)
    host = (urlparse((info or {}).get("webpage_url") or url).hostname or "").lower().removeprefix("www.")
    return re.sub(r"[^a-z0-9.-]", "", host)[:40]


def build_download_stem(
    style: str,
    title: str,
    author: str = "",
    tag: str = "",
    number_part: str = "",
    fallback: str = "video_baixado",
) -> str:
    """Nome do arquivo sem extensão.

    classic: Título            basic: Título - Autor            pretty: Título - Autor (1080p, h264, site)
    `number_part` (ex.: ' - 02 - Nome') entra logo após o título, usado quando a página tem vários vídeos.
    """
    style = normalize_filename_style(style)
    stem = safe_file_stem(title, fallback=fallback) + number_part
    author = safe_file_stem(author, fallback="", max_len=60)
    if style in ("basic", "pretty") and author:
        stem += f" - {author}"
    if style == "pretty" and tag:
        stem += f" ({tag})"
    return stem
