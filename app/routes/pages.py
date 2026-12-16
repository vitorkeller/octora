"""Rotas de páginas: servem a interface React (SPA) e a verificação de saúde.

O backend só entrega o `index.html` do build; o React cuida da interface e do estado da UI. Todo o
processamento (análise, debug, download) continua nas rotas da API: /debug, /download-stream, /download e /file.
"""

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, PlainTextResponse

from app.config import WEB_DIR

router = APIRouter()

# Abas válidas em /settings/{aba} (os rótulos ficam no frontend).
SETTINGS_TABS = ("appearance", "privacy", "advanced", "general", "terms", "credits")

_NO_BUILD = (
    "Interface ainda não compilada.\n"
    "Rode `cd frontend && npm install && npm run build` (ou use o Docker, que já faz isso)."
)


def _index(status_code: int = 200) -> Response:
    index = WEB_DIR / "index.html"
    if not index.is_file():
        return PlainTextResponse(_NO_BUILD, status_code=503)
    # index.html nunca é guardado em cache: ele aponta para os arquivos com hash do build mais recente.
    return FileResponse(index, status_code=status_code, headers={"Cache-Control": "no-cache"})


@router.get("/", include_in_schema=False)
async def home():
    """Tela inicial (campo do link, aviso de Serviços Suportados e opções de download)."""
    return _index()


@router.get("/settings/", include_in_schema=False)
async def settings_page():
    """Página de configurações (aba Aparência por padrão)."""
    return _index()


@router.get("/settings/{tab}", include_in_schema=False)
async def settings_tab(tab: str):
    """Link direto para uma aba, ex.: /settings/advanced. Aba desconhecida devolve 404 (a interface mostra o aviso)."""
    return _index(200 if tab in SETTINGS_TABS else 404)


@router.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Ícone na raiz (navegadores o pedem sozinhos, mesmo sem <link rel="icon">)."""
    icon = WEB_DIR / "favicon.ico"
    if not icon.is_file():
        return PlainTextResponse("not found", status_code=404)
    return FileResponse(icon, media_type="image/x-icon")


@router.api_route("/health", methods=["GET", "HEAD"])
async def health():
    """Verificação de saúde
    (usada por serviços de hospedagem e monitores, que às vezes usam HEAD, para saber se o app está no ar).
    """
    return {"status": "ok"}
