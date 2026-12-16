"""Andamento do download em bytes, mostrado na fila do navegador (evento SSE `progress`)."""

import os
import re
import time
from collections.abc import Callable

from app.services.naming import build_download_stem

# Com que frequência (no máximo) o progresso em bytes é enviado ao navegador.
PROGRESS_INTERVAL_S = 0.2


class ProgressTracker:
    """Converte os callbacks `progress_hooks` do yt-dlp em eventos {"type": "progress", ...}.

    Por que isto existe: um vídeo do YouTube é baixado como DUAS transferências (vídeo e áudio) que depois são
    juntadas. Sem somar as duas, a barra iria até 100%, voltaria a 0% e iria de novo. Aqui os bytes de cada
    transferência terminada são acumulados por item e o total nunca diminui (`peak`), então a barra só avança.
    """

    def __init__(
        self,
        filename_style: str,
        emit: Callable[[dict], None],
        interval: float = PROGRESS_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._style = filename_style
        self._emit = emit
        self._interval = interval
        self._clock = clock
        self._last_sent: float | None = None
        self._finished: dict[int, dict[str, int]] = {}  # item -> {arquivo parcial: bytes}
        self._peak: dict[int, int] = {}  # item -> maior valor já informado

    @staticmethod
    def entry_key(d: dict) -> int:
        """Número do item (autonumber do yt-dlp); cai para o sufixo `_N.` do nome do arquivo, ou 1."""
        info = d.get("info_dict") or {}
        if info.get("autonumber") is not None:
            return int(info["autonumber"])
        match = re.search(r"_(\d+)\.", os.path.basename(d.get("filename") or ""))
        return int(match.group(1)) if match else 1

    def display_name(self, d: dict) -> str:
        """Nome provisório mostrado na fila enquanto baixa (o nome final sai no evento 'complete')."""
        info = d.get("info_dict") or {}
        author = info.get("uploader") or info.get("channel") or info.get("creator") or ""
        stem = build_download_stem(self._style, str(info.get("title") or ""), author=str(author))
        single_stream = not info.get("requested_formats")
        ext = (info.get("ext") if single_stream else "") or "mp4"
        return f"{stem}.{ext}"

    def update(self, d: dict, force: bool = False) -> None:
        """Processa um evento do yt-dlp. `force` ignora o intervalo mínimo (usado quando uma transferência termina)."""
        now = self._clock()
        if not force and self._last_sent is not None and now - self._last_sent < self._interval:
            return
        self._last_sent = now

        key = self.entry_key(d)
        info = d.get("info_dict") or {}
        fname = d.get("filename") or ""
        done = self._finished.setdefault(key, {})
        current = int(d.get("downloaded_bytes") or 0)
        current_total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
        finished = d.get("status") == "finished"
        if finished:
            done[fname] = int(d.get("total_bytes") or current or 0)
            current = current_total = 0

        base = sum(size for name, size in done.items() if finished or name != fname)
        downloaded = max(base + current, self._peak.get(key, 0))
        self._peak[key] = downloaded

        requested = info.get("requested_formats") or []
        sizes = [int(f.get("filesize") or f.get("filesize_approx") or 0) for f in requested]
        if sizes and all(sizes):
            total = sum(sizes)
        elif current_total:
            total = base + current_total
        elif finished and len(done) >= max(len(requested), 1):
            total = base
        else:
            total = 0  # o servidor ainda não sabe o tamanho: a interface mostra uma barra indeterminada
        total = max(total, downloaded) if total else 0

        self._emit(
            {
                "type": "progress",
                "index": key,
                "filename": self.display_name(d),
                "downloaded_bytes": downloaded,
                "total_bytes": total or None,
            }
        )
