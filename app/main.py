"""Ponto de entrada da aplicação FastAPI: API REST + entrega da interface React (build do Vite)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import WEB_DIR, ensure_work_dirs
from app.routes import debug, download, files, pages
from app.services.cookies import cleanup_stale_cookie_files
from app.services.storage import cleanup_stale_work_files


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Prepara a área temporária ao iniciar e remove sobras antigas de execuções anteriores."""
    ensure_work_dirs()
    cleanup_stale_work_files()
    cleanup_stale_cookie_files()
    yield


class AssetFiles(StaticFiles):
    """Arquivos do build (nomes com hash do conteúdo): podem ficar em cache pelo navegador para sempre."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app = FastAPI(title="octora", lifespan=lifespan)

# check_dir=False: o app sobe mesmo sem o build; "/" avisa como compilar a interface.
app.mount("/assets", AssetFiles(directory=str(WEB_DIR / "assets"), check_dir=False), name="assets")
app.mount("/licenses", StaticFiles(directory=str(WEB_DIR / "licenses"), check_dir=False), name="licenses")

octora_dir = WEB_DIR / "octora"
if not octora_dir.is_dir():
    fallback_octora = WEB_DIR.parent / "public" / "octora"
    if fallback_octora.is_dir():
        octora_dir = fallback_octora

if octora_dir.is_dir():
    app.mount("/octora", StaticFiles(directory=str(octora_dir), check_dir=False), name="octora")

app.include_router(pages.router)
app.include_router(debug.router)
app.include_router(download.router)
app.include_router(files.router)
