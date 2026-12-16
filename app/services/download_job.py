"""Um download em segundo plano: tenta as fontes e formatos, valida os arquivos e os registra para entrega.

O `DownloadJob` roda em uma thread própria (o yt-dlp é síncrono) e conversa com a rota SSE só por uma fila de
eventos (`job.events`). Tipos de evento enviados ao navegador:

    summary   resumo técnico atualizado (modo debug)       log       uma linha de log
    progress  bytes baixados / total do item                complete  arquivos prontos para baixar em /file/{token}
    error     falha final, com diagnóstico                  eof       fim do stream (sempre é o último)

Garantias que a rota SSE e os testes podem assumir:
  * o último evento é sempre `eof`, mesmo que algo inesperado aconteça (a vaga de download é devolvida e os
    temporários e o arquivo de cookies são apagados no `finally`);
  * exceto quando o navegador cancela, o job termina com exatamente um `complete` OU um `error`.
"""

import io
import logging
import os
import queue
import re
import threading
import time
from dataclasses import dataclass

import yt_dlp

from app.config import (
    BLOCK_STATUSES,
    HTTP_NON_FORMAT_STATUSES,
    MAX_DOWNLOAD_BYTES,
    MAX_MULTI_VIDEOS,
    WORK_DIR,
)
from app.services.cookies import describe_cookie_info, remove_cookie_file
from app.services.diagnosis import (
    apply_failure_to_summary,
    apply_findings_to_summary,
    diagnose_failure,
    limit_failure,
)
from app.services.html_inspector import inspect_html_media
from app.services.http_diagnostics import (
    build_http_failure_info,
    build_source_failure,
    describe_sent_headers,
    log_http_detail,
)
from app.services.images import download_page_images
from app.services.limits import MediaLimitError, SlotLease
from app.services.media import (
    build_cli_preview,
    build_ydl_logger,
    collect_output_media,
    collect_subtitle_files,
    download_with_dedupe,
    validate_media_file,
)
from app.services.naming import build_download_stem, quality_tag, site_label
from app.services.profiles import apply_common_ydl_opts, build_source_profile, infer_profile_from_url_and_info
from app.services.progress import ProgressTracker
from app.services.qualities import analyze_videos
from app.services.storage import cleanup_prefix, register_ready_file, remove_file, safe_file_stem
from app.services.urls import is_safe_public_url, redact_url

logger = logging.getLogger("octora.download")

# Resultado de uma tentativa (fonte x formato).
_OK, _FAILED, _SKIP_OTHER_FORMATS = "ok", "failed", "skip_other_formats"


class DownloadAborted(Exception):
    """O navegador cancelou (ou fechou) o download: interrompe o trabalho e limpa os temporários."""


@dataclass(frozen=True)
class JobOptions:
    """Escolhas do usuário para este download (já convertidas dos campos do formulário)."""

    filename_style: str = "classic"
    subtitle_lang: str = ""
    subtitle_auto: bool = False
    wants_images: bool = False
    wants_mute: bool = False


def sanitize_subtitle_lang(value: str) -> str:
    """Código de idioma seguro para usar em opções do yt-dlp e em nomes de arquivo (ex.: 'pt-BR')."""
    return re.sub(r"[^A-Za-z0-9_-]", "", (value or "").strip())[:20]


class DownloadJob:
    """Um download completo, executado em uma thread (o yt-dlp é bloqueante).

    Contrato com a rota SSE: tudo o que o usuário vê sai por `events` (fila thread-safe) e o último evento é
    sempre `eof`. Antes dele há exatamente um `complete` ou um `error` (exceto se o cliente cancelou).
    O job é dono da vaga de download, do cookie temporário e dos arquivos parciais: `run()` os libera num
    `finally`, qualquer que seja o desfecho — assim uma falha em um ponto qualquer não vaza vaga nem disco.
    """

    def __init__(
        self,
        clean_url: str,
        selected_format: str,
        profile: dict,
        options: JobOptions,
        slot: SlotLease,
        file_id: str,
    ):
        self.url = clean_url
        self.selected_format = selected_format.strip()
        self.profile = profile
        self.opts = options
        self.slot = slot

        self.events: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()

        self.prefix = os.path.join(WORK_DIR, file_id)
        self.img_prefix = os.path.join(WORK_DIR, f"img_{file_id}")
        self.file_id = file_id
        self.output_template = f"{self.prefix}_%(autonumber)s.%(ext)s"

        self.log_buf = io.StringIO()
        self.summary: dict = {}
        self.progress = ProgressTracker(options.filename_style, self.emit)
        self.item_meta: dict[int, dict] = {}  # autonumber -> título/autor/posição (para nomear os arquivos)
        self.fmt_list = [self.selected_format] if self.selected_format else profile["format_candidates"]

        self.delivered = False
        self.limit_error: MediaLimitError | None = None
        self.last_err: str | None = None
        self.source_failures: list[dict] = []
        self.last_findings: dict = {}
        self._last_pct_logged = -1

    # ---------------------------------------------------------------- eventos

    def emit(self, payload: dict) -> None:
        """Publica um evento SSE (chamável de qualquer thread)."""
        self.events.put(payload)

    def log(self, line: str) -> None:
        """Linha de log mostrada no modo debug."""
        self.emit({"type": "log", "line": line})

    def cancel(self) -> None:
        """Pede o cancelamento; é cooperativo: o job para no próximo ponto de verificação (hooks do yt-dlp)."""
        self.cancel_event.set()

    def _check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise DownloadAborted()

    # ---------------------------------------------------------------- ciclo de vida

    def run(self) -> None:
        """Corpo da thread de trabalho. Nunca levanta exceção: tudo vira evento (ver o docstring do módulo)."""
        try:
            self._announce_start()
            self._download_from_sources()
            if not self.delivered and not self.limit_error and self.opts.wants_images:
                self._images_only_fallback()
            if not self.delivered:
                self._report_failure()
        except DownloadAborted:
            self.log("[CANCEL] Download cancelado pelo navegador; temporários apagados.")
        except Exception as exc:  # bug inesperado: o navegador precisa de um erro, não de um stream mudo
            logger.exception("falha inesperada no download")
            message = f"Erro interno ({type(exc).__name__}). Tente novamente."
            self.summary["error"] = message
            self.emit({"type": "error", "summary": self.summary, "error": message, "line": f"[EXCEPTION] {exc!r}"})
        finally:
            cleanup_prefix(self.prefix)
            cleanup_prefix(self.img_prefix)
            remove_cookie_file(self.profile)
            self.slot.release()
            self.events.put({"type": "eof"})

    def _announce_start(self) -> None:
        profile = self.profile
        first_fmt = self.selected_format or profile["format_candidates"][0]
        impersonate = profile["impersonate_client"] or (
            "indisponível" if not profile["curl_cffi_installed"] else "desativado"
        )
        self.summary = {
            "url": self.url,
            "profile": profile["profile_name"],
            "host": profile["host"],
            "format_selector": first_fmt,
            "cli_preview": build_cli_preview(self.url, first_fmt, self.output_template, profile),
            "impersonate": impersonate,
            "has_custom_referer": bool(profile.get("custom_referer")),
            "has_custom_cookie": bool(profile.get("has_custom_cookie")),
            "has_custom_user_agent": bool(profile.get("has_custom_user_agent")),
            "cookie_info": profile.get("cookie_info"),
            "work_dir": WORK_DIR,
            "output_template": self.output_template,
            "extractor": None,
            "title": None,
            "webpage_url": None,
            "final_path": None,
            "filename": None,
            "download_url": None,
            "size_bytes": 0,
            "files": [],
            "video_count": 0,
            "image_count": 0,
            "wants_images": self.opts.wants_images,
            "filename_style": self.opts.filename_style,
            "mute": self.opts.wants_mute,
            "subtitle_lang": self.opts.subtitle_lang or None,
            "subtitle_count": 0,
            "success": False,
            "error": None,
        }
        self.emit(
            {
                "type": "summary",
                "summary": self.summary,
                "line": (
                    f"[PROFILE] domínio={profile['host']} | perfil={profile['profile_name']} | "
                    f"impersonate={impersonate} | cookie={self.summary['has_custom_cookie']} | "
                    f"chunk={profile['http_chunk_size']}B | frag={profile['concurrent_fragment_downloads']} | "
                    f"aria2={profile['use_aria2']}"
                ),
            }
        )
        self.log(f"[INIT] Área temporária (apagada após o envio): {WORK_DIR} | Template: {self.output_template}")
        self.log(describe_cookie_info(profile.get("cookie_info"), bool(profile.get("has_custom_user_agent"))))

    # ---------------------------------------------------------------- fontes e formatos

    def _download_from_sources(self) -> None:
        """Tenta a página; se falhar, descobre fontes alternativas no HTML (iframes, manifestos) e tenta cada uma.

        Para cada fonte, os formatos são testados em ordem. Um erro HTTP que não depende do formato (401/403/404/
        410/429) pula os demais formatos daquela fonte; um `MediaLimitError` encerra tudo.
        """
        sources = [{"url": self.url, "referer": self.profile.get("referer") or self.url, "kind": "page", "depth": 0}]
        discovery_done = False
        page_blocked = False
        index = 0
        # `sources` cresce durante o laço (a descoberta acrescenta candidatos), por isso o índice manual.
        while index < len(sources) and not self.delivered and not self.limit_error:
            self._check_cancelled()
            source = sources[index]
            source_url = source.get("url") or ""
            if not is_safe_public_url(source_url):
                self.log(f"[SSRF_SKIPPED] Fonte ignorada: {redact_url(source_url)}")
                index += 1
                continue
            source_profile = build_source_profile(self.profile, source, self.url)

            for fmt_number, fmt in enumerate(self.fmt_list, start=1):
                self._check_cancelled()
                outcome, http_info = self._attempt(source, index, len(sources), source_profile, fmt, fmt_number)
                if outcome == _OK or self.limit_error:
                    break
                if index == 0 and http_info.get("status") in BLOCK_STATUSES:
                    page_blocked = True
                if outcome == _SKIP_OTHER_FORMATS:
                    break

            if not self.delivered and not self.limit_error and index == 0 and not discovery_done:
                discovery_done = True
                self._discover_alternatives(sources, page_blocked)
            index += 1

    def _build_ydl_opts(self, fmt: str, source_profile: dict) -> dict:
        ydl_opts = {
            "format": fmt,
            "outtmpl": self.output_template,
            "merge_output_format": "mp4",
            "playlistend": MAX_MULTI_VIDEOS,
            "max_filesize": MAX_DOWNLOAD_BYTES,
            "verbose": True,
            "socket_timeout": 15,
            "retries": 2,
            "fragment_retries": 3,
            "http_chunk_size": source_profile["http_chunk_size"],
            "concurrent_fragment_downloads": source_profile["concurrent_fragment_downloads"],
            "http_headers": source_profile["headers"],
            "logger": build_ydl_logger(self.log_buf, event_sink=self.emit),
            "progress_hooks": [self._progress_hook],
            "postprocessor_hooks": [self._postprocessor_hook],
        }
        apply_common_ydl_opts(ydl_opts, source_profile)
        if self.opts.subtitle_lang:
            ydl_opts.update(
                {
                    "writesubtitles": True,
                    "writeautomaticsub": self.opts.subtitle_auto,
                    "subtitleslangs": [self.opts.subtitle_lang],
                    "subtitlesformat": "srt/vtt/best",
                    "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}],
                }
            )
        if source_profile["use_aria2"]:
            ydl_opts["external_downloader"] = "aria2c"
            ydl_opts["external_downloader_args"] = [
                "--console-log-level=notice",
                "--summary-interval=2",
                "--max-connection-per-server=8",
                "--split=8",
                "--min-split-size=1M",
            ]
        return ydl_opts

    def _attempt(
        self, source: dict, source_index: int, source_count: int, source_profile: dict, fmt: str, fmt_number: int
    ) -> tuple[str, dict]:
        """Uma tentativa com uma fonte e um formato. Devolve (resultado, info HTTP da falha, se houve)."""
        source_url = source.get("url") or ""
        cleanup_prefix(self.prefix)
        attempt_cli = build_cli_preview(source_url, fmt, self.output_template, source_profile)
        self.summary.update(
            {
                "format_selector": fmt,
                "cli_preview": attempt_cli,
                "source_url": source_url,
                "source_kind": source.get("kind"),
            }
        )
        self.emit(
            {
                "type": "summary",
                "summary": self.summary,
                "line": (
                    f"[ATTEMPT source={source_index + 1}/{source_count} format={fmt_number}/{len(self.fmt_list)}] "
                    f"{attempt_cli}"
                ),
            }
        )
        sent = describe_sent_headers(source_profile["headers"], source_profile.get("impersonate_client"))
        self.log(f"[ATTEMPT_HEADERS] tipo={source.get('kind')} | {sent}")

        started = time.perf_counter()
        attempt_log_start = self.log_buf.tell()
        try:
            with yt_dlp.YoutubeDL(self._build_ydl_opts(fmt, source_profile)) as ydl:
                info = download_with_dedupe(ydl, source_url, self.log)
                self._deliver(info, source, source_url, attempt_log_start)
            return _OK, {}
        except Exception as exc:
            return self._handle_attempt_failure(exc, source, source_index, source_url, fmt_number, started)

    def _handle_attempt_failure(
        self, exc: Exception, source: dict, source_index: int, source_url: str, fmt_number: int, started: float
    ) -> tuple[str, dict]:
        if self.cancel_event.is_set() or isinstance(exc, (DownloadAborted, yt_dlp.utils.DownloadCancelled)):
            raise DownloadAborted() from exc
        cleanup_prefix(self.prefix)
        if isinstance(exc, MediaLimitError):
            self.limit_error = exc  # tentar outro formato/fonte não muda a duração: encerra o download
            self.log(f"[LIMIT] {exc}")
            return _FAILED, {}

        self.last_err = f"{type(exc).__name__}: {exc}"
        http_info = build_http_failure_info(exc, int((time.perf_counter() - started) * 1000))
        self.source_failures.append(build_source_failure(source, source_url, http_info, self.last_err))
        self.log(f"[ATTEMPT_FAIL source={source_index + 1} format={fmt_number}] {self.last_err}")
        detail = io.StringIO()
        log_http_detail(detail, "HTTP_DETAIL", source_url, source.get("kind"), http_info)
        for line in detail.getvalue().splitlines():
            self.log(line)
        if http_info.get("status") in HTTP_NON_FORMAT_STATUSES:
            self.log(
                f"[ATTEMPT_SKIP_FORMATS] HTTP {http_info['status']} independe do formato; "
                "não repetindo esta fonte com os demais formatos."
            )
            return _SKIP_OTHER_FORMATS, http_info
        return _FAILED, http_info

    def _discover_alternatives(self, sources: list[dict], page_blocked: bool) -> None:
        """Depois que a página falhou: varre o HTML e acrescenta à lista as fontes alternativas encontradas."""
        log_start = self.log_buf.tell()
        findings = inspect_html_media(self.url, self.profile, self.log_buf)
        for line in self.log_buf.getvalue()[log_start:].splitlines():
            if line:
                self.log(line)
        self.last_findings = findings
        apply_findings_to_summary(self.summary, findings, self.profile)
        self.emit({"type": "summary", "summary": self.summary})

        variant = findings.get("working_variant")
        if variant:
            self.profile["header_variant"] = variant
            self.log(f"[HEADER_VARIANT] usando '{variant['name']}' nas requisições do yt-dlp à página.")
            if page_blocked:
                sources.insert(
                    1, {"url": self.url, "referer": variant.get("referer") or "", "kind": "page_variant", "depth": 0}
                )
        known = {item.get("url") for item in sources}
        for candidate in findings.get("candidate_urls") or []:
            cand_url = candidate.get("url")
            if cand_url and cand_url not in known and is_safe_public_url(cand_url):
                sources.append(candidate)
                known.add(cand_url)
        self.log(
            f"[FALLBACK_DISCOVERY] {len(sources) - 1} fonte(s) alternativa(s) encontrada(s) em "
            f"{len(findings.get('inspected_pages') or [])} página(s)."
        )

    # ---------------------------------------------------------------- callbacks do yt-dlp

    def _progress_hook(self, d: dict) -> None:
        if self.cancel_event.is_set():
            raise yt_dlp.utils.DownloadCancelled("Download cancelado pelo navegador.")
        status = d.get("status")
        if status == "downloading":
            self._log_download_percent(d)
            self.progress.update(d)
        elif status == "finished":
            info = d.get("info_dict") or {}
            if info.get("autonumber") is not None:
                self.item_meta[int(info["autonumber"])] = {
                    "title": info.get("title"),
                    "uploader": info.get("uploader") or info.get("channel") or info.get("creator"),
                    "playlist_index": info.get("playlist_index"),
                }
            self.progress.update(d, force=True)
            self.log(f"[HOOK:finished] arquivo_baixado={d.get('filename')}")

    def _log_download_percent(self, d: dict) -> None:
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        pct = int(((d.get("downloaded_bytes") or 0) / total) * 100) if total else -1
        if pct != -1 and pct == self._last_pct_logged:
            return
        self._last_pct_logged = pct
        speed = d.get("_speed_str", "").strip()
        source = d.get("url") or (d.get("info_dict") or {}).get("url")
        target = d.get("tmpfilename") or d.get("filename")
        self.log(
            f"[HOOK:downloading]{f' ({pct}%)' if pct >= 0 else ''}{f' [{speed}]' if speed else ''} "
            f"origem={source} -> destino={target}"
        )

    def _postprocessor_hook(self, d: dict) -> None:
        if self.cancel_event.is_set():
            raise yt_dlp.utils.DownloadCancelled("Download cancelado pelo navegador.")
        if d.get("status") == "finished":
            self.log(f"[POSTPROCESSOR] filepath={(d.get('info_dict') or {}).get('filepath')}")

    # ---------------------------------------------------------------- entrega dos arquivos

    def _deliver(self, info: dict, source: dict, source_url: str, attempt_log_start: int) -> None:
        """Valida os arquivos gerados, dá nome a cada um, registra para /file/{token} e envia o evento `complete`."""
        refined_profile, _ = infer_profile_from_url_and_info(source_url, self.selected_format, info=info)
        title = str(info.get("title") or "video")
        safe_title = safe_file_stem(title, fallback="video_baixado")
        self.summary.update(
            {
                "profile": refined_profile,
                "extractor": info.get("extractor_key") or info.get("extractor"),
                "title": title,
                "webpage_url": info.get("webpage_url"),
                "resolved_url": source_url,
                "source_kind": source.get("kind"),
            }
        )

        media_files = collect_output_media(self.prefix)
        self.log(f"[FILES] Arquivos gerados na área temporária: {media_files}")
        if not media_files:
            tail = self.log_buf.getvalue()[attempt_log_start:]
            last_error = next(
                (ln.split("ERROR:", 1)[1].strip() for ln in reversed(tail.splitlines()) if "ERROR:" in ln), ""
            )
            raise FileNotFoundError(
                "Nenhum arquivo de mídia foi gerado pelo yt-dlp."
                + (f" Último erro: {last_error[:300]}" if last_error else "")
            )

        videos, failed, names_by_number, first_error = self._register_videos(
            info, source_url, title, safe_title, media_files
        )
        subtitles = self._register_subtitles(safe_title, names_by_number, failed)
        cleanup_prefix(self.prefix)

        if not videos:
            raise first_error or FileNotFoundError("Nenhum vídeo válido foi gerado.")
        expected = max(analyze_videos(info)["unique_count"], len(media_files)) if len(media_files) > 1 else 1
        if len(media_files) > 1 and len(videos) < expected:
            failed.append(
                {
                    "kind": "video",
                    "source": "(vídeos não baixados)",
                    "error": f"{expected - len(videos)} vídeo(s) não puderam ser baixados; veja o log para os motivos.",
                }
            )

        images = None
        if self.opts.wants_images and not self.cancel_event.is_set():
            images = download_page_images(self.url, self.profile, safe_title, self.img_prefix, self.log)

        if self.cancel_event.is_set():
            for ready in videos + subtitles + list((images or {}).get("files") or []):
                remove_file(ready.get("path"))
            raise DownloadAborted()

        self.delivered = True
        self._emit_complete(videos, images, failed, title, subtitles)

    def _register_videos(
        self, info: dict, source_url: str, title: str, safe_title: str, media_files: list[str]
    ) -> tuple[list[dict], list[dict], dict[int, str], Exception | None]:
        """Valida e registra cada vídeo. Em listas com vários vídeos, a falha de um não derruba os outros."""
        is_multi = len(media_files) > 1
        videos: list[dict] = []
        failed: list[dict] = []
        used_names: set[str] = set()
        names_by_number: dict[int, str] = {}
        first_error: Exception | None = None
        max_index = max([len(media_files)] + [int(m.get("playlist_index") or 0) for m in self.item_meta.values()])
        pad = max(2, len(str(max_index)))

        for pos, src_file in enumerate(media_files, start=1):
            self._check_cancelled()
            base_name = os.path.basename(src_file)
            num_match = re.match(r"^" + re.escape(self.file_id) + r"_(\d+)\.", base_name)
            meta = self.item_meta.get(int(num_match.group(1)), {}) if num_match else {}
            try:
                size_bytes, probe = validate_media_file(src_file, self.opts.wants_mute, self.log)
                number_part = ""
                if is_multi:
                    number_part = f" - {int(meta.get('playlist_index') or pos):0{pad}d}"
                    entry_stem = safe_file_stem(meta.get("title") or "", fallback="")
                    if entry_stem and entry_stem != safe_title:
                        number_part += f" - {entry_stem[:80]}"
                author = meta.get("uploader") or info.get("uploader") or info.get("channel") or ""
                name = build_download_stem(
                    self.opts.filename_style,
                    title,
                    author=author,
                    tag=quality_tag(probe, site_label(info, source_url)),
                    number_part=number_part,
                ) + (os.path.splitext(src_file)[1] or ".mp4")
                if name in used_names:  # dois itens com o mesmo nome: acrescenta a posição
                    name = f"{os.path.splitext(name)[0]} ({pos}){os.path.splitext(name)[1]}"
                used_names.add(name)
                if num_match:
                    names_by_number[int(num_match.group(1))] = name

                token, ready_path = register_ready_file(src_file, name)
                videos.append(
                    {
                        "kind": "video",
                        "filename": name,
                        "download_url": f"/file/{token}",
                        "size_bytes": size_bytes,
                        "path": ready_path,
                    }
                )
            except Exception as exc:
                if not is_multi:
                    raise  # um vídeo só: a falha dele é a falha do download
                first_error = first_error or exc
                failed.append(
                    {"kind": "video", "source": base_name, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                )
                self.log(f"[FILE_SKIPPED] {base_name} | {type(exc).__name__}: {exc}")
        return videos, failed, names_by_number, first_error

    def _register_subtitles(self, safe_title: str, names_by_number: dict[int, str], failed: list[dict]) -> list[dict]:
        lang = self.opts.subtitle_lang
        if not lang:
            return []
        subtitles: list[dict] = []
        for sub_path, number, code in collect_subtitle_files(self.prefix):
            try:
                size = os.path.getsize(sub_path)
                if size == 0:
                    continue
                video_name = names_by_number.get(number) or f"{safe_title}.mp4"
                name = f"{os.path.splitext(video_name)[0]}.{code}.srt"
                token, ready_path = register_ready_file(sub_path, name)
                subtitles.append(
                    {
                        "kind": "subtitle",
                        "filename": name,
                        "download_url": f"/file/{token}",
                        "size_bytes": size,
                        "path": ready_path,
                    }
                )
            except OSError as exc:
                self.log(f"[SUBTITLE_SKIPPED] {os.path.basename(sub_path)} | {exc}")
        if not subtitles:
            self.log(f"[SUBTITLES] Nenhuma legenda '{lang}' disponível para esta mídia.")
            failed.append(
                {"kind": "subtitle", "source": lang, "error": f"Legenda '{lang}' não disponível para este vídeo."}
            )
        return subtitles

    def _emit_complete(
        self, videos: list[dict], images: dict | None, failed: list[dict], title: str, subtitles: list[dict]
    ) -> None:
        """Registra o resultado final (vídeos + legendas + imagens opcionais) e avisa o navegador."""
        image_files = list((images or {}).get("files") or [])
        all_files = videos + subtitles + image_files
        public = [{k: f[k] for k in ("kind", "filename", "download_url", "size_bytes")} for f in all_files]
        total_bytes = sum(int(f.get("size_bytes") or 0) for f in all_files)
        first = all_files[0]
        all_failed = (failed + list((images or {}).get("failed") or []))[:20]
        self.summary.update(
            {
                "title": self.summary.get("title") or title,
                "files": public,
                "video_count": len(videos),
                "image_count": len(image_files),
                "subtitle_count": len(subtitles),
                "failed_files": all_failed,
                "final_path": first.get("path"),
                "filename": first["filename"],
                "download_url": first["download_url"],
                "size_bytes": total_bytes,
                "success": True,
            }
        )
        for f in public:
            self.log(f"[FILE_READY] {f['kind']} | {f['filename']} -> {f['download_url']} ({f['size_bytes']} bytes)")
        if len(all_files) == 1:
            done = f"[DONE] Arquivo pronto ({total_bytes} bytes): {first['filename']} -> {first['download_url']}"
        else:
            done = (
                f"[DONE] {len(videos)} vídeo(s), {len(subtitles)} legenda(s) e {len(image_files)} imagem(ns) "
                f"prontos ({total_bytes} bytes)" + (f" | {len(all_failed)} falha(s)" if all_failed else "")
            )
        self.emit(
            {
                "type": "complete",
                "summary": self.summary,
                "filename": first["filename"],
                "download_url": first["download_url"],
                "files": public,
                "video_count": len(videos),
                "image_count": len(image_files),
                "subtitle_count": len(subtitles),
                "failed": all_failed,
                "line": done,
            }
        )

    # ---------------------------------------------------------------- falhas

    def _images_only_fallback(self) -> None:
        """Nenhum vídeo veio, mas o usuário pediu as imagens da página: entrega só elas."""
        self.log("[IMAGES] Nenhum vídeo foi obtido; tentando baixar apenas as imagens da página (opção ativada).")
        title = self.summary.get("title") or self.profile.get("host") or "imagens"
        result = download_page_images(
            self.url, self.profile, safe_file_stem(title, "imagens"), self.img_prefix, self.log
        )
        if result["files"]:
            self.delivered = True
            self.summary["note"] = "Nenhum vídeo foi baixado; foram entregues apenas as imagens da página."
            self._emit_complete([], result, [], title, [])

    def _report_failure(self) -> None:
        if self.limit_error:
            diag = limit_failure(str(self.limit_error))
            secondary: list[dict] = []
        else:
            diag = diagnose_failure(
                self.last_findings,
                self.source_failures,
                bool(self.profile.get("has_custom_cookie")),
                bool(self.profile.get("custom_referer")),
                self.last_err,
                self.log_buf.getvalue(),
                {
                    "cookie_info": self.profile.get("cookie_info"),
                    "has_custom_user_agent": self.profile.get("has_custom_user_agent"),
                },
            )
            secondary = (self.last_findings.get("failures") or []) + [
                f for f in self.source_failures if f.get("kind") not in ("page", "page_variant")
            ]
        apply_failure_to_summary(self.summary, diag, secondary)
        fallback = "Falha ao baixar: nenhum extrator reconheceu a página ou as fontes públicas encontradas."
        self.emit(
            {
                "type": "error",
                "summary": self.summary,
                "error": diag["error"],
                "line": f"[EXCEPTION] {self.last_err or fallback}",
            }
        )
