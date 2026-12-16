"""Perfis por domínio: cabeçalhos, formatos candidatos e opções comuns do yt-dlp."""

import re
import shutil
from urllib.parse import urlparse

from app.config import DEFAULT_FORMAT, DIRECT_MEDIA_EXTS
from app.services.cookies import analyze_cookie
from app.services.http_diagnostics import headers_for_variant
from app.services.network import (
    HAS_IMPERSONATE,
    JS_RUNTIMES,
    build_impersonate_target,
    default_user_agent_for_client,
)
from app.services.urls import same_site_host


def infer_profile_from_url_and_info(
    url: str, selected_format: str = "", info: dict | None = None
) -> tuple[str, list[str]]:
    """Infere o perfil e a ordem de formatos com base na URL e no conteúdo/extrator identificado."""
    chosen_fmt = (selected_format or "").strip()
    if chosen_fmt:
        return "selected_quality", [chosen_fmt]

    parsed = urlparse(url)
    path_lower = (parsed.path or "").lower()
    query_lower = (parsed.query or "").lower()

    extractor_name = ""
    is_playlist = False
    has_multiple_entries = False

    if isinstance(info, dict):
        extractor_name = str(info.get("extractor_key") or info.get("extractor") or "").lower()
        entries = info.get("entries")
        if isinstance(entries, list):
            has_multiple_entries = len(entries) > 1
        is_playlist = info.get("_type") == "playlist" or has_multiple_entries

    if path_lower.endswith((".m3u8", ".mpd")) or "m3u8" in query_lower or "mpd" in query_lower:
        return "stream_manifest", [
            DEFAULT_FORMAT,
            "best[ext=mp4]/best",
            "worst",
        ]

    if path_lower.endswith(DIRECT_MEDIA_EXTS):
        return "direct_media", [
            "best[ext=mp4]/best",
            DEFAULT_FORMAT,
            "worst",
        ]

    if is_playlist or any(k in path_lower or k in query_lower for k in ("playlist", "list=", "album", "collection")):
        return "collection_adaptive", [
            DEFAULT_FORMAT,
            "best[ext=mp4]/best",
            "worst",
        ]

    if extractor_name and extractor_name != "generic":
        return f"extractor_{extractor_name}", [
            DEFAULT_FORMAT,
            "best[ext=mp4]/best",
            "worst",
        ]

    return "web_page_adaptive", [
        DEFAULT_FORMAT,
        "best[ext=mp4]/best",
        "worst[ext=mp4]/worst",
    ]


def build_domain_profile(
    url: str,
    selected_format: str = "",
    fast_mode: bool = True,
    custom_referer: str = "",
    custom_cookie: str = "",
    use_aria2: bool = False,
    use_impersonate: bool = True,
    impersonate_client: str = "chrome",
    info: dict | None = None,
    custom_user_agent: str = "",
) -> dict:
    """Monta cabeçalhos, formatos, impersonation e parâmetros de velocidade conforme a URL/conteúdo."""
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    scheme = parsed.scheme or "https"
    base_origin = f"{scheme}://{parsed.netloc}" if parsed.netloc else ""
    cleaned_referer = custom_referer.strip()
    cleaned_cookie = custom_cookie.strip()
    referer = cleaned_referer or (url if host else "")

    impersonate_target = build_impersonate_target(impersonate_client) if use_impersonate else None
    active_client = impersonate_client if impersonate_target is not None else None

    headers = {
        "User-Agent": default_user_agent_for_client(active_client or impersonate_client),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Sec-Fetch-Mode": "navigate",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        headers["Referer"] = referer
    if base_origin:
        headers["Origin"] = base_origin
    cookie_info, usable_cookie = analyze_cookie(cleaned_cookie)
    if usable_cookie:
        headers["Cookie"] = usable_cookie
    cleaned_user_agent = re.sub(r"[\r\n]+", " ", custom_user_agent or "").strip()[:400]
    if cleaned_user_agent:
        headers["User-Agent"] = cleaned_user_agent

    profile_name, format_candidates = infer_profile_from_url_and_info(url, selected_format, info=info)
    aria2_available = bool(use_aria2 and shutil.which("aria2c"))

    return {
        "profile_name": profile_name,
        "host": host,
        "referer": referer,
        "custom_referer": cleaned_referer,
        "has_custom_cookie": bool(cleaned_cookie),
        "cookie_info": cookie_info,
        "has_custom_user_agent": bool(cleaned_user_agent),
        "headers": headers,
        "format_candidates": format_candidates,
        "http_chunk_size": 10485760 if fast_mode else 4194304,
        "concurrent_fragment_downloads": 8 if fast_mode else 4,
        "use_aria2": aria2_available,
        "impersonate_target": impersonate_target,
        "impersonate_client": active_client,
        "curl_cffi_installed": HAS_IMPERSONATE,
    }


def apply_common_ydl_opts(ydl_opts: dict, profile: dict):
    """Aplica opções comuns (como impersonate e cookies) ao dicionário de opções do yt-dlp."""
    if profile.get("impersonate_target") is not None:
        ydl_opts["impersonate"] = profile["impersonate_target"]
    ydl_opts.setdefault("js_runtimes", {name: dict(cfg) for name, cfg in JS_RUNTIMES.items()})
    headers = ydl_opts.get("http_headers") or {}
    if profile.get("cookie_file") and headers.get("Cookie"):
        ydl_opts["cookiefile"] = profile["cookie_file"]
        ydl_opts["http_headers"] = {k: v for k, v in headers.items() if k.lower() != "cookie"}


def build_source_profile(profile: dict, source: dict, original_url: str) -> dict:
    """Cria cabeçalhos próprios para a URL encontrada, preservando cookies e User-Agent."""
    candidate_profile = dict(profile)
    headers = dict(profile.get("headers") or {})
    original_host = (urlparse(original_url).hostname or "").lower()
    source_host = (urlparse(source.get("url") or "").hostname or "").lower()
    if not same_site_host(original_host, source_host):
        headers.pop("Cookie", None)

    # Variante de Referer/Origin que funcionou na inspeção da página raiz: vale só para a própria página.
    variant = profile.get("header_variant")
    if variant and source.get("kind") in ("page", "page_variant"):
        candidate_profile["headers"] = headers_for_variant(headers, variant)
        candidate_profile["referer"] = variant.get("referer") or ""
        return candidate_profile

    custom_referer = profile.get("custom_referer")
    referer = custom_referer or source.get("referer") or original_url
    if referer:
        headers["Referer"] = referer
        parsed_referer = urlparse(referer)
        if parsed_referer.scheme and parsed_referer.netloc:
            headers["Origin"] = f"{parsed_referer.scheme}://{parsed_referer.netloc}"

    if source.get("kind") in ("media", "media_manifest", "media_manifest_variant", "probe"):
        headers["Accept"] = "*/*"
        headers["Sec-Fetch-Mode"] = "cors"
        headers["Sec-Fetch-Dest"] = "empty"
        referer_host = (urlparse(referer or "").hostname or "").lower()
        target_host = (urlparse(source.get("url") or "").hostname or "").lower()
        headers["Sec-Fetch-Site"] = "same-origin" if same_site_host(referer_host, target_host) else "cross-site"
        headers.pop("Upgrade-Insecure-Requests", None)
        headers.pop("Origin", None)

    candidate_profile["headers"] = headers
    candidate_profile["referer"] = referer
    return candidate_profile
