"""Mídia e yt-dlp: validação com ffprobe, logger, comando equivalente e download com deduplicação."""

import glob
import io
import json
import os
import re
import shutil
import subprocess

from app.config import IGNORED_OUTPUT_EXTENSIONS, MAX_DOWNLOAD_BYTES, MAX_MULTI_VIDEOS, OUTPUT_MEDIA_EXTENSIONS
from app.services.limits import MediaLimitError, check_duration
from app.services.qualities import dedupe_playlist_entries


def probe_media_file(file_path: str) -> dict:
    """Inspeciona o arquivo gerado com ffprobe sem reencodar."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return {"status": "skipped", "reason": "ffprobe_not_found"}

    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                file_path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            return {
                "status": "invalid",
                "reason": (proc.stderr or proc.stdout or f"ffprobe exit {proc.returncode}").strip()[:300],
            }

        data = json.loads(proc.stdout or "{}")
        streams = data.get("streams") or []
        fmt_info = data.get("format") or {}

        video_streams = [s for s in streams if s.get("codec_type") == "video"]
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

        if not video_streams:
            return {"status": "invalid", "reason": "no_video_stream"}

        v0 = video_streams[0]
        width = v0.get("width")
        height = v0.get("height")
        vcodec = v0.get("codec_name") or "unknown"
        acodec = audio_streams[0].get("codec_name") if audio_streams else None
        duration = fmt_info.get("duration") or v0.get("duration")

        return {
            "status": "valid",
            "resolution": f"{width}x{height}" if width and height else "unknown",
            "vcodec": vcodec,
            "has_audio": bool(audio_streams),
            "acodec": acodec,
            "duration": duration,
        }
    except Exception as exc:
        return {"status": "skipped", "reason": f"{type(exc).__name__}: {exc}"}


def strip_audio_track(file_path: str) -> dict:
    """Remove todas as faixas de áudio do arquivo (sem reencodar o vídeo), substituindo o original.

    Retorna {"stripped": bool, "reason": str}. Levanta RuntimeError se o ffmpeg não existir ou falhar.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg não encontrado: é necessário para baixar o vídeo sem áudio.")
    base, ext = os.path.splitext(file_path)
    tmp_path = f"{base}.mute{ext}"
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                file_path,
                "-map",
                "0:v",
                "-c",
                "copy",
                "-an",
                "-sn",
                "-dn",
                tmp_path,
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if proc.returncode != 0 or not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
            raise RuntimeError(f"ffmpeg falhou ao remover o áudio: {(proc.stderr or '').strip()[:300]}")
        os.replace(tmp_path, file_path)
        return {"stripped": True, "reason": "audio_removed"}
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def validate_media_file(path: str, wants_mute: bool, log) -> tuple[int, dict]:
    """Confere o arquivo gerado e, se pedido, remove o áudio. Devolve (tamanho em bytes, resultado do ffprobe).

    Levanta FileNotFoundError (vazio), ValueError (grande demais / inválido / áudio não removido) ou
    MediaLimitError (duração acima do limite). Esta é a última barreira antes de o arquivo ser entregue: a duração
    só é conhecida com certeza aqui para fontes que não informam `duration` antes de baixar.
    """
    size_bytes = os.path.getsize(path)
    if size_bytes == 0:
        raise FileNotFoundError("Arquivo gerado está vazio (0 bytes).")
    if size_bytes > MAX_DOWNLOAD_BYTES:
        raise ValueError("Arquivo excede o tamanho máximo permitido.")

    probe = probe_media_file(path)
    log(f"[VALIDATION] {json.dumps(probe, ensure_ascii=False)}")
    if probe.get("status") == "invalid":
        raise ValueError(f"Arquivo inválido segundo ffprobe: {probe.get('reason')}")
    check_duration({"duration": probe.get("duration")})

    if wants_mute and probe.get("has_audio") is not False:
        strip_audio_track(path)
        size_bytes = os.path.getsize(path)
        probe = probe_media_file(path)
        log(f"[MUTE] áudio removido de {os.path.basename(path)} | {json.dumps(probe, ensure_ascii=False)}")
        if probe.get("has_audio"):
            raise ValueError("O áudio não pôde ser removido do arquivo.")
    return size_bytes, probe


def collect_output_media(prefix: str) -> list[str]:
    """Arquivos de mídia gerados pelo yt-dlp para o prefixo (ignora parciais, legendas e metadados)."""
    generated = sorted(glob.glob(f"{prefix}*"))
    media = [f for f in generated if f.lower().endswith(OUTPUT_MEDIA_EXTENSIONS)]
    if media:
        return media
    return [f for f in generated if os.path.isfile(f) and not f.lower().endswith(IGNORED_OUTPUT_EXTENSIONS)]


def collect_subtitle_files(prefix: str) -> list[tuple[str, int, str]]:
    """Legendas (.srt) geradas junto com os vídeos: (caminho, número do item, código do idioma)."""
    found: list[tuple[str, int, str]] = []
    pattern = re.compile(r"^" + re.escape(os.path.basename(prefix)) + r"_(\d+)\.(.+)\.srt$", re.IGNORECASE)
    for path in sorted(glob.glob(f"{prefix}*.srt")):
        match = pattern.match(os.path.basename(path))
        if match:
            found.append((path, int(match.group(1)), match.group(2)))
    return found


def _drop_overlong(entries: list, log) -> list:
    """Descarta os itens da lista cuja duração conhecida passa do limite; se nenhum sobrar, recusa tudo."""
    kept, first_error = [], None
    for entry in entries:
        try:
            check_duration(entry if isinstance(entry, dict) else None)
            kept.append(entry)
        except MediaLimitError as exc:
            first_error = first_error or exc
    if first_error and not kept:
        raise first_error
    if first_error:
        log(f"[VIDEOS] {len(entries) - len(kept)} vídeo(s) acima do limite de duração foram ignorados.")
    return kept


def download_with_dedupe(ydl, source_url: str, log) -> dict:
    """Extrai sem processar, remove vídeos repetidos da lista e só então baixa tudo.

    Em páginas/álbuns com vários vídeos, falhas individuais não derrubam os demais (ignoreerrors só no download).
    """
    raw = ydl.extract_info(source_url, download=False, process=False)
    if not isinstance(raw, dict):
        raise RuntimeError("O extrator não retornou informações para esta URL.")
    if raw.get("_type") != "playlist":
        check_duration(raw)  # antes de baixar: não gasta banda/disco com um vídeo que seria recusado
    else:
        ydl.params["playlistend"] = MAX_MULTI_VIDEOS
        entries = raw.get("entries")
        if isinstance(entries, list):
            unique, duplicates = dedupe_playlist_entries(entries)
            unique = _drop_overlong(unique, log)
            kept = unique[:MAX_MULTI_VIDEOS]
            raw["entries"] = kept
            limit_note = f" | limitado a {MAX_MULTI_VIDEOS}" if len(unique) > MAX_MULTI_VIDEOS else ""
            log(
                f"[VIDEOS] ocorrências={len(entries)} | vídeos únicos={len(kept)} | "
                f"duplicados ignorados={duplicates}{limit_note}"
            )
            if len(kept) > 1:
                ydl.params["ignoreerrors"] = "only_download"
        else:
            log(f"[VIDEOS] lista de vídeos sob demanda; baixando até {MAX_MULTI_VIDEOS} itens.")
            ydl.params["ignoreerrors"] = "only_download"
    result = ydl.process_ie_result(raw, download=True)
    if not isinstance(result, dict):
        raise RuntimeError("O yt-dlp não retornou informações após o download.")
    return result


def build_ydl_logger(buf: io.StringIO, event_sink=None):
    """Cria um logger que grava os logs do yt-dlp em buffer e envia eventos em tempo real."""
    last_pct = {"val": None}
    seen_post_paths = set()

    class YDLLogger:
        def _emit(self, prefix: str, msg: str):
            if not msg:
                return
            for raw_line in str(msg).splitlines():
                line_str = raw_line.strip()
                if not line_str:
                    continue

                pct_match = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line_str)
                if pct_match:
                    pct_num = int(float(pct_match.group(1)))
                    step = (pct_num // 5) * 5
                    if last_pct["val"] is not None and step <= last_pct["val"]:
                        continue
                    last_pct["val"] = step

                if "[Merger]" in line_str or "[VideoConvertor]" in line_str or "[Fixup" in line_str:
                    path_match = re.search(r'Merging formats into "([^"]+)"|Destination:\s*(.+)$', line_str)
                    if path_match:
                        target_p = (path_match.group(1) or path_match.group(2) or "").strip()
                        if target_p in seen_post_paths:
                            continue
                        seen_post_paths.add(target_p)

                line = f"{prefix} {line_str}"
                buf.write(line + "\n")
                if event_sink:
                    event_sink({"type": "log", "line": line})

        def debug(self, msg):
            self._emit("[DEBUG]", msg)

        def warning(self, msg):
            self._emit("[WARN] ", msg)

        def error(self, msg):
            self._emit("[ERROR]", msg)

    return YDLLogger()


def build_cli_preview(url: str, fmt: str, outtmpl: str, profile: dict, skip_download: bool = False) -> str:
    """Monta uma prévia do comando CLI equivalente para exibição no console de debug."""
    parts = [
        "yt-dlp",
        "--verbose",
        "--socket-timeout 15",
        f"--http-chunk-size {profile['http_chunk_size']}",
        f"--concurrent-fragments {profile['concurrent_fragment_downloads']}",
    ]
    if profile.get("impersonate_client"):
        parts.append(f"--impersonate {profile['impersonate_client']}")
    if profile.get("referer"):
        parts.append(f'--referer "{profile["referer"]}"')
    if profile.get("has_custom_user_agent"):
        parts.append(f'--user-agent "{(profile.get("headers") or {}).get("User-Agent", "")}"')
    if profile.get("has_custom_cookie"):
        parts.append('--add-header "Cookie: [INFORMADO]"')
    parts.append(f'-f "{fmt}"')
    if skip_download:
        parts.append("--skip-download")
    else:
        parts.extend(["--merge-output-format mp4", f'-o "{outtmpl}"'])
    parts.append(f'"{url}"')
    return " ".join(parts)


def count_formats_and_entries(info: dict) -> tuple[int, int]:
    """Conta o total de formatos e entradas extraídas de info_dict."""
    if not isinstance(info, dict):
        return 0, 0
    entries = info.get("entries")
    if isinstance(entries, list):
        valid_entries = [e for e in entries if isinstance(e, dict)]
        total_fmts = sum(len(e.get("formats") or []) for e in valid_entries)
        return total_fmts, len(valid_entries)
    return len(info.get("formats") or []), 0
