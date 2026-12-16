"""Rota /debug: diagnóstico sem download."""

import io
import os
import time

import yt_dlp
from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse

from app.config import WORK_DIR, ensure_work_dirs
from app.routes.guards import admit, flag
from app.services.cookies import describe_cookie_info, ensure_cookie_file, remove_cookie_file
from app.services.diagnosis import apply_failure_to_summary, apply_findings_to_summary, diagnose_failure
from app.services.html_inspector import inspect_html_media
from app.services.http_diagnostics import (
    build_http_failure_info,
    build_source_failure,
    describe_sent_headers,
    log_http_detail,
)
from app.services.media import build_cli_preview, build_ydl_logger, count_formats_and_entries
from app.services.profiles import (
    apply_common_ydl_opts,
    build_domain_profile,
    build_source_profile,
    infer_profile_from_url_and_info,
)
from app.services.qualities import (
    analyze_videos,
    build_quality_tiers,
    extract_quality_options,
    extract_subtitle_options,
)

router = APIRouter()


@router.post("/debug")
def debug_url(  # síncrona de propósito: o FastAPI a executa em threadpool e não trava o event loop
    request: Request,
    url: str = Form(...),
    selected_format: str = Form(""),
    custom_referer: str = Form(""),
    custom_cookie: str = Form(""),
    fast_mode: str = Form("true"),
    use_impersonate: str = Form("true"),
    impersonate_client: str = Form("chrome"),
    custom_user_agent: str = Form(""),
):
    """Inspeciona a URL via yt-dlp e também varre o HTML em busca de iframes/mídias/manifestos."""
    url = admit(request, url)  # rate limit + URL pública (sem isto o /debug servia de ponte para a rede interna)
    ensure_work_dirs()
    profile = build_domain_profile(
        url,
        selected_format,
        flag(fast_mode),
        custom_referer,
        custom_cookie,
        use_aria2=False,
        use_impersonate=flag(use_impersonate),
        impersonate_client=impersonate_client,
        custom_user_agent=custom_user_agent,
    )
    ensure_cookie_file(profile, url)
    try:
        return _inspect(url, selected_format, profile)
    finally:
        remove_cookie_file(profile)  # o arquivo de cookies não pode sobrar nem quando a inspeção falha


def _inspect(url: str, selected_format: str, profile: dict) -> JSONResponse:
    """Roda a inspeção estática do HTML + a extração do yt-dlp (sem baixar) e monta a resposta do /debug."""
    fmt = profile["format_candidates"][0]
    log_buf = io.StringIO()
    dummy_out = os.path.join(WORK_DIR, "preview_%(autonumber)s.%(ext)s")
    cli_cmd = build_cli_preview(url, fmt, dummy_out, profile, skip_download=True)

    summary = {
        "url": url,
        "profile": profile["profile_name"],
        "host": profile["host"],
        "format_selector": fmt,
        "cli_preview": cli_cmd,
        "impersonate": profile["impersonate_client"]
        or ("indisponível" if not profile["curl_cffi_installed"] else "desativado"),
        "has_custom_referer": bool(profile.get("custom_referer")),
        "has_custom_cookie": bool(profile.get("has_custom_cookie")),
        "has_custom_user_agent": bool(profile.get("has_custom_user_agent")),
        "cookie_info": profile.get("cookie_info"),
        "extractor": None,
        "title": None,
        "webpage_url": None,
        "formats_count": 0,
        "entries_count": 0,
        "qualities_extracted": False,
        "iframes_count": 0,
        "media_urls_count": 0,
        "embed_findings_count": 0,
        "video_count": 0,
        "video_occurrences": 0,
        "video_duplicates": 0,
        "images_count": 0,
        "image_samples": [],
        "manifest_count": 0,
        "hls_manifest_count": 0,
        "dash_manifest_count": 0,
        "playlist_variant_count": 0,
        "segment_count": 0,
        "resolved_url": url,
        "source_kind": "page",
        "diagnostic": None,
        "failure_kind": None,
        "failure_stage": None,
        "failure_label": None,
        "success": False,
        "error": None,
    }

    log_buf.write(
        f"[HEADERS_INFO] cookie_enviado={summary['has_custom_cookie']} | "
        f"referer_customizado={summary['has_custom_referer']} | "
        f"user_agent={profile['headers'].get('User-Agent')}\n"
    )

    log_buf.write(describe_cookie_info(profile.get("cookie_info"), bool(profile.get("has_custom_user_agent"))) + "\n")

    html_findings = inspect_html_media(url, profile, log_buf)
    apply_findings_to_summary(summary, html_findings, profile)
    if html_findings.get("working_variant"):
        profile["header_variant"] = html_findings["working_variant"]
        log_buf.write(
            f"[HEADER_VARIANT] usando '{html_findings['working_variant']['name']}' nas requisições do yt-dlp à página.\n"
        )

    candidates = html_findings.get("candidate_urls") or []
    page_source = {"url": url, "referer": profile.get("referer") or url, "kind": "page", "depth": 0}
    has_manifest = any(c.get("kind") in ("media_manifest", "media_manifest_variant") for c in candidates)

    if has_manifest and candidates:
        sources = list(candidates) + [page_source]
        log_buf.write(f"[DEBUG_SOURCE_ORDER] {len(candidates)} candidato(s)/manifesto(s) antes da página original.\n")
    elif candidates:
        sources = [page_source] + list(candidates)
    else:
        # Mesmo com a página raiz recusada na inspeção estática, o yt-dlp ainda é tentado uma vez
        # (com a variação de cabeçalhos que funcionou, se houver) para registrar o diagnóstico dele.
        sources = [page_source]
        if html_findings.get("blocked_status"):
            log_buf.write(
                "[DEBUG_SOURCE_ORDER] página raiz recusada na inspeção estática; tentando o yt-dlp na página uma vez.\n"
            )

    info = None
    selected_source = None
    last_attempt_source = page_source
    last_error = html_findings.get("blocked_status")
    qualities = []
    source_failures: list[dict] = []

    for source_index, source in enumerate(sources, start=1):
        source_url = source.get("url")
        if not source_url:
            continue
        source_profile = build_source_profile(profile, source, url)
        source_fmt = selected_format.strip() or fmt
        last_attempt_source = source
        summary["resolved_url"] = source_url
        summary["source_kind"] = source.get("kind")
        summary["cli_preview"] = build_cli_preview(
            source_url, source_fmt, dummy_out, source_profile, skip_download=True
        )
        source_opts = {
            "format": source_fmt,
            "verbose": True,
            "skip_download": True,
            "socket_timeout": 15,
            "http_headers": source_profile["headers"],
            "logger": build_ydl_logger(log_buf),
        }
        apply_common_ydl_opts(source_opts, source_profile)
        log_buf.write(
            f"[EXTRACT_ATTEMPT {source_index}/{len(sources)}] tipo={source.get('kind')} url={source_url} | "
            f"enviado: {describe_sent_headers(source_profile['headers'], source_profile.get('impersonate_client'))}\n"
        )
        attempt_started = time.perf_counter()
        try:
            with yt_dlp.YoutubeDL(source_opts) as ydl:
                candidate_info = ydl.extract_info(source_url, download=False)
            candidate_qualities = extract_quality_options(candidate_info)
            if candidate_info and (candidate_qualities or info is None):
                info = candidate_info
                qualities = candidate_qualities
                selected_source = source
            if candidate_qualities:
                break
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {str(exc)}"
            last_error = err_msg
            http_info = build_http_failure_info(exc, int((time.perf_counter() - attempt_started) * 1000))
            source_failures.append(build_source_failure(source, source_url, http_info, err_msg))

            if "UnsupportedError" in err_msg or "Unsupported URL" in err_msg:
                log_buf.write(f"[EXPECTED_FALLBACK] {source_url} ({source.get('kind')}) | {err_msg}\n")
            else:
                log_buf.write(f"[EXTRACT_ATTEMPT_FAIL] {source_url} | {err_msg}\n")
                log_http_detail(log_buf, "HTTP_DETAIL", source_url, source.get("kind"), http_info)

    if info:
        refined_profile, _ = infer_profile_from_url_and_info(
            selected_source.get("url", url), selected_format, info=info
        )
        fmts_count, entries_count = count_formats_and_entries(info)
        qualities = extract_quality_options(info)
        summary["profile"] = refined_profile
        summary["success"] = True
        summary["extractor"] = info.get("extractor_key") or info.get("extractor")
        summary["title"] = info.get("title")
        summary["webpage_url"] = info.get("webpage_url")
        summary["formats_count"] = fmts_count
        summary["entries_count"] = entries_count
        analysis = analyze_videos(info)
        summary["video_count"] = analysis["unique_count"]
        summary["video_occurrences"] = analysis["total_entries"] or analysis["unique_count"]
        summary["video_duplicates"] = analysis["duplicates"]
        if analysis["total_entries"]:
            log_buf.write(
                f"[VIDEOS] ocorrências={analysis['total_entries']} | vídeos únicos={analysis['unique_count']} | "
                f"duplicados ignorados={analysis['duplicates']} | "
                f"{'vários vídeos: a qualidade escolhida vale para todos' if analysis['multi'] else 'um único vídeo'}\n"
            )
        summary["qualities_extracted"] = len(qualities) > 0
        summary["resolved_url"] = selected_source.get("url") if selected_source else url
        summary["source_kind"] = selected_source.get("kind") if selected_source else "page"
        resolved_profile = build_source_profile(profile, selected_source or page_source, url)
        summary["cli_preview"] = build_cli_preview(
            summary["resolved_url"], selected_format.strip() or fmt, dummy_out, resolved_profile, skip_download=True
        )
        if not qualities:
            log_buf.write("[QUALITIES] Extração concluída, mas nenhum formato/qualidade foi informado pelo extrator.\n")
    else:
        summary["success"] = False
        if last_attempt_source:
            summary["resolved_url"] = last_attempt_source.get("url")
            summary["source_kind"] = last_attempt_source.get("kind")
            failed_profile = build_source_profile(profile, last_attempt_source, url)
            summary["cli_preview"] = build_cli_preview(
                last_attempt_source.get("url"),
                selected_format.strip() or fmt,
                dummy_out,
                failed_profile,
                skip_download=True,
            )
        diag = diagnose_failure(
            html_findings,
            source_failures,
            bool(profile.get("has_custom_cookie")),
            bool(profile.get("custom_referer")),
            last_error,
            log_buf.getvalue(),
            {"cookie_info": profile.get("cookie_info"), "has_custom_user_agent": profile.get("has_custom_user_agent")},
        )
        apply_failure_to_summary(
            summary,
            diag,
            (html_findings.get("failures") or [])
            + [f for f in source_failures if f.get("kind") not in ("page", "page_variant")],
        )
        log_buf.write(f"[QUALITIES] Nenhuma qualidade extraída. Diagnóstico: {summary['diagnostic']}\n")

    tier_info = build_quality_tiers(info)
    subtitle_options = extract_subtitle_options(info)
    if info:
        log_buf.write(
            f"[TIERS] maior_altura={tier_info['max_height']} | padrão={tier_info['default']} | "
            f"legendas={[s['lang'] for s in subtitle_options] or 'nenhuma'}\n"
        )

    logs = log_buf.getvalue().strip()
    if len(logs) > 25000:
        logs = "[...log truncado mostrando os últimos 25.000 caracteres...]\n" + logs[-25000:]

    return JSONResponse(
        {
            "summary": summary,
            "qualities": qualities,
            "tiers": tier_info["tiers"],
            "default_tier": tier_info["default"],
            "subtitles": subtitle_options,
            "html_findings": html_findings,
            "logs": logs or "Nenhum log retornado pelo yt-dlp.",
        }
    )
