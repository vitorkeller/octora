"""Armazenamento temporário: arquivos prontos para envio, limpeza e nomes seguros."""

import glob
import logging
import mimetypes
import os
import shutil
import threading
import time
import uuid

from app.config import MAX_WORK_DIR_BYTES, READY_DIR, READY_TTL_SECONDS, WORK_DIR, ensure_work_dirs

logger = logging.getLogger("octora.storage")


class QuotaExceededError(RuntimeError):
    """A área temporária (WORK_DIR) está cheia; as rotas traduzem isto em HTTP 503."""


# Arquivos prontos aguardando o download: token -> metadados (caminho, nome, tipo, criação).
# Nota: mantido em memória de processo; em deploy com múltiplos workers/instâncias, use armazenamento compartilhado.
READY_FILES: dict[str, dict] = {}
READY_LOCK = threading.Lock()


def remove_file(path: str | None) -> None:
    """Apaga o arquivo temporário do disco (falhas são registradas, nunca derrubam o pedido)."""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        logger.warning("não foi possível remover %s", path, exc_info=True)


def cleanup_prefix(prefix: str):
    """Remove todos os arquivos temporários de um prefixo."""
    for p in glob.glob(f"{prefix}*"):
        remove_file(p)


def get_work_dir_size_bytes() -> int:
    """Calcula o espaço total ocupado atualmente na área temporária WORK_DIR."""
    total = 0
    for root, _dirs, files in os.walk(WORK_DIR):
        for name in files:
            p = os.path.join(root, name)
            try:
                if os.path.isfile(p):
                    total += os.path.getsize(p)
            except OSError:
                pass
    return total


def ensure_work_quota(incoming_bytes: int = 0) -> None:
    """Garante que o espaço usado em WORK_DIR não ultrapasse MAX_WORK_DIR_BYTES.
    A cota é checada ao ACEITAR um pedido (e ao registrar cada arquivo pronto), não durante o download: vários
    downloads simultâneos ainda podem passar do teto por alguns minutos (ver "Limitações conhecidas").
    """
    cleanup_expired_ready_files()
    if get_work_dir_size_bytes() + max(0, incoming_bytes) > MAX_WORK_DIR_BYTES:
        raise QuotaExceededError("Limite de espaço temporário no servidor atingido. Tente novamente em instantes.")


def cleanup_expired_ready_files(max_age_seconds: int = READY_TTL_SECONDS):
    """Remove arquivos prontos antigos (acima do TTL) ou cujo arquivo já sumiu do disco."""
    now = time.time()
    with READY_LOCK:
        expired = [
            token
            for token, meta in READY_FILES.items()
            if (now - meta.get("created_at", now)) > max_age_seconds or not os.path.exists(meta.get("path", ""))
        ]
        for token in expired:
            meta = READY_FILES.pop(token, None)
            if meta:
                remove_file(meta.get("path"))


def cleanup_stale_work_files(max_age_seconds: int = READY_TTL_SECONDS):
    """Na inicialização, apaga sobras antigas da área temporária (execuções interrompidas)."""
    now = time.time()
    for folder in (WORK_DIR, READY_DIR):
        for path in glob.glob(os.path.join(folder, "*")):
            try:
                if os.path.isfile(path) and now - os.path.getmtime(path) > max_age_seconds:
                    os.remove(path)
            except OSError:
                pass


def safe_file_stem(value: str, fallback: str = "arquivo", max_len: int = 120) -> str:
    stem = "".join(c for c in str(value or "") if c.isalnum() or c in (" ", "-", "_")).strip()
    return stem[:max_len].rstrip() or fallback


def register_ready_file(src_path: str, download_name: str) -> tuple[str, str]:
    """Move o arquivo para a pasta de prontos e o registra para /file/{token}."""
    ensure_work_dirs()
    # Sem `incoming_bytes`: o arquivo de origem já está dentro de WORK_DIR e já foi contado (contar de novo
    # dobrava o tamanho e recusava arquivos que cabiam).
    ensure_work_quota()
    ext = os.path.splitext(src_path)[1] or os.path.splitext(download_name)[1] or ""
    token = str(uuid.uuid4())
    ready_path = os.path.join(READY_DIR, f"{token}{ext}")
    shutil.move(src_path, ready_path)
    media_type = mimetypes.guess_type(download_name)[0] or "application/octet-stream"
    with READY_LOCK:
        READY_FILES[token] = {
            "path": ready_path,
            "filename": download_name,
            "media_type": media_type,
            "created_at": time.time(),
        }
    return token, ready_path
