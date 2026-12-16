"""Rotas de download: /download-stream (SSE, usada pela interface) e /download (arquivo direto, compatibilidade).

A lógica do download em si fica em `app.services.download_job.DownloadJob`; aqui só ficam a admissão do pedido
(rate limit, URL pública, cota de disco, vaga de download), a conversão dos campos do formulário e o SSE.
"""

import asyncio
import io
import json
import os
import queue
import threading
import time
import uuid

import yt_dlp
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.config import (
    MAX_CONCURRENT_DOWNLOADS,
    MAX_DOWNLOAD_BYTES,
    MAX_MULTI_VIDEOS,
    WORK_DIR,
    ensure_work_dirs,
)
from app.routes.guards import admit, ensure_disk_quota, flag
from app.services.cookies import ensure_cookie_file, remove_cookie_file
from app.services.download_job import DownloadJob, JobOptions, sanitize_subtitle_lang
from app.services.html_inspector import inspect_html_media
from app.services.limits import DownloadSlots, MediaLimitError, SlotLease, check_duration
from app.services.naming import normalize_filename_style
from app.services.profiles import apply_common_ydl_opts, build_domain_profile, build_source_profile
from app.services.storage import remove_file, safe_file_stem
from app.services.urls import is_safe_public_url

router = APIRouter()

SLOTS = DownloadSlots(MAX_CONCURRENT_DOWNLOADS)


def _check_admission(request: Request, raw_url: str) -> str:
    """Rate limit, URL pública e cota de disco. Bloqueante (DNS e varredura de disco): na rota async, rode em thread."""
    clean_url = admit(request, raw_url)
    ensure_work_dirs()
    ensure_disk_quota()
    return clean_url


def _take_slot() -> SlotLease:
    """Pega uma vaga de download sem esperar; 429 se todas estiverem ocupadas. Quem pega SEMPRE deve devolver."""
    slot = SLOTS.acquire()
    if slot is None:
        raise HTTPException(
            status_code=429,
            detail="Servidor ocupado com o limite máximo de downloads simultâneos. Tente novamente em instantes.",
        )
    return slot


def _admit_download(request: Request, raw_url: str) -> tuple[str, SlotLease]:
    """Admissão completa para rotas síncronas (`def`), que o FastAPI já executa em threadpool."""
    return _check_admission(request, raw_url), _take_slot()


@router.post("/download-stream")
async def download_stream(
    request: Request,
    url: str = Form(...),
    selected_format: str = Form(""),
    custom_referer: str = Form(""),
    custom_cookie: str = Form(""),
    fast_mode: str = Form("true"),
    use_aria2: str = Form("false"),
    use_impersonate: str = Form("true"),
    impersonate_client: str = Form("chrome"),
    custom_user_agent: str = Form(""),
    download_images: str = Form("false"),
    filename_style: str = Form("classic"),
    subtitle_lang: str = Form(""),
    subtitle_auto: str = Form("false"),
    mute: str = Form("false"),
):
    """Executa o download em tempo real via SSE e disponibiliza os arquivos prontos em /file/{token}."""
    # `validate_public_url` resolve DNS e a cota varre o disco: ambos bloqueiam. Fazê-los direto numa rota `async`
    # congelaria o event loop (e todos os streams SSE em andamento) enquanto um DNS lento responde.
    clean_url = await run_in_threadpool(_check_admission, request, url)
    # A vaga é pega DEPOIS, sem nenhum `await` até o job assumi-la: assim um cancelamento do cliente não a deixa presa.
    slot = _take_slot()

    profile = None
    try:
        profile = build_domain_profile(
            clean_url,
            selected_format,
            flag(fast_mode),
            custom_referer,
            custom_cookie,
            use_aria2=flag(use_aria2),
            use_impersonate=flag(use_impersonate),
            impersonate_client=impersonate_client,
            custom_user_agent=custom_user_agent,
        )
        ensure_cookie_file(profile, clean_url)
        job = DownloadJob(
            clean_url,
            selected_format,
            profile,
            JobOptions(
                filename_style=normalize_filename_style(filename_style),
                subtitle_lang=sanitize_subtitle_lang(subtitle_lang),
                subtitle_auto=flag(subtitle_auto),
                wants_images=flag(download_images),
                wants_mute=flag(mute),
            ),
            slot,
            file_id=str(uuid.uuid4()),
        )
        # A partir daqui a thread é a dona da vaga e do arquivo de cookies (liberados no `finally` de job.run).
        threading.Thread(target=job.run, daemon=True).start()
    except BaseException:
        # Qualquer falha antes de a thread existir: sem isto a vaga ficava presa para sempre (bug já visto:
        # três erros seguidos deixavam o servidor respondendo 429 até reiniciar).
        if profile is not None:
            remove_cookie_file(profile)
        slot.release()
        raise

    return StreamingResponse(
        _event_stream(request, job),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _next_event(events: queue.Queue):
    try:
        return events.get(timeout=0.5)
    except queue.Empty:
        return None


async def _event_stream(request: Request, job: DownloadJob):
    """Envia os eventos do job como SSE; se o navegador sair, cancela o job (apaga temporários e libera a vaga)."""
    loop = asyncio.get_running_loop()
    last_check = time.monotonic()
    try:
        while True:
            item = await loop.run_in_executor(None, _next_event, job.events)
            if item is None or time.monotonic() - last_check >= 0.5:
                last_check = time.monotonic()
                if await request.is_disconnected():
                    break
            if item is None:
                continue
            if item.get("type") == "eof":
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
    finally:
        job.cancel()
        job.slot.release()


@router.post("/download")
def download_video(request: Request, url: str = Form(...)):
    """Endpoint direto de arquivo para compatibilidade (roda em threadpool via def)."""
    clean_url, slot = _admit_download(request, url)
    final_path: str | None = None
    handed_off = False  # True quando o FileResponse assume a limpeza do arquivo e da vaga
    try:
        profile = build_domain_profile(clean_url, "", True, "", "", use_aria2=False, use_impersonate=True)
        output_template = os.path.join(WORK_DIR, f"{uuid.uuid4()}.%(ext)s")
        ydl_opts = {
            "format": profile["format_candidates"][0],
            "outtmpl": output_template,
            "merge_output_format": "mp4",
            "noplaylist": True,
            "playlistend": MAX_MULTI_VIDEOS,
            "max_filesize": MAX_DOWNLOAD_BYTES,
            "quiet": True,
            "no_warnings": True,
        }

        # `sources` cresce durante o laço (a descoberta acrescenta candidatos), por isso o enumerate sobre a lista.
        sources = [{"url": clean_url, "referer": profile.get("referer") or clean_url, "kind": "page", "depth": 0}]
        info = None
        downloaded_file = None
        last_error: Exception | None = None
        for source_index, source in enumerate(sources):
            source_url = source.get("url") or ""
            if not is_safe_public_url(source_url):
                continue
            source_profile = build_source_profile(profile, source, clean_url)
            source_opts = {
                **ydl_opts,
                "http_chunk_size": source_profile["http_chunk_size"],
                "concurrent_fragment_downloads": source_profile["concurrent_fragment_downloads"],
                "http_headers": source_profile["headers"],
            }
            apply_common_ydl_opts(source_opts, source_profile)
            try:
                with yt_dlp.YoutubeDL(source_opts) as ydl:
                    # Extrai primeiro (sem baixar) para recusar vídeos longos ANTES de gastar banda e disco.
                    info = ydl.extract_info(source_url, download=False)
                    check_duration(info)
                    info = ydl.process_ie_result(info, download=True)
                    downloaded_file = ydl.prepare_filename(info)
                break
            except MediaLimitError:
                raise
            except Exception as exc:
                last_error = exc
                if source_index == 0:
                    findings = inspect_html_media(clean_url, profile, io.StringIO())
                    for cand in findings.get("candidate_urls") or []:
                        if is_safe_public_url(cand.get("url", "")):
                            sources.append(cand)
        if not info or not downloaded_file:
            raise last_error or yt_dlp.utils.DownloadError("Nenhuma fonte extraível foi encontrada.")

        safe_title = safe_file_stem(str(info.get("title") or "video"), fallback="video_baixado")
        base, _ = os.path.splitext(downloaded_file)
        final_path = f"{base}.mp4" if os.path.exists(f"{base}.mp4") else downloaded_file
        if not os.path.exists(final_path):
            raise HTTPException(status_code=500, detail="Falha ao gerar o arquivo de vídeo.")
        if os.path.getsize(final_path) > MAX_DOWNLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Arquivo excede o tamanho máximo permitido.")

        def cleanup_after_response() -> None:
            """Roda depois do envio (ou da desconexão): apaga o arquivo e devolve a vaga."""
            remove_file(final_path)
            slot.release()

        response = FileResponse(
            path=final_path,
            filename=f"{safe_title}{os.path.splitext(final_path)[1]}",
            media_type="video/mp4",
            background=BackgroundTask(cleanup_after_response),
        )
        handed_off = True
        return response

    except HTTPException:
        raise
    except ValueError as exc:  # inclui MediaLimitError
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except yt_dlp.utils.DownloadError as exc:
        raise HTTPException(status_code=400, detail=f"yt-dlp DownloadError: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro interno ({type(exc).__name__}): {exc}") from exc
    finally:
        if not handed_off:
            remove_file(final_path)  # arquivo baixado mas recusado/quebrado não pode ficar no disco
            slot.release()
