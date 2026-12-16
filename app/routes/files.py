"""Rota de entrega dos arquivos prontos."""

import os

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse

from app.services.storage import READY_FILES, READY_LOCK, cleanup_expired_ready_files, remove_file

router = APIRouter()


@router.get("/file/{token}")
async def serve_ready_file(token: str, background_tasks: BackgroundTasks):
    """Entrega o arquivo processado via stream HTTP e remove do disco após o envio."""
    cleanup_expired_ready_files()
    with READY_LOCK:
        meta = READY_FILES.get(token)

    if not meta or not os.path.exists(meta.get("path", "")):
        raise HTTPException(status_code=404, detail="Arquivo não encontrado ou já expirado.")

    file_path = meta["path"]
    filename = meta["filename"]

    def after_send():
        with READY_LOCK:
            READY_FILES.pop(token, None)
        remove_file(file_path)

    background_tasks.add_task(after_send)
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type=meta.get("media_type") or "video/mp4",
    )
