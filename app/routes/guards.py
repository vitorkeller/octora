"""Verificações e utilidades comuns às rotas que acessam a rede: rate limit, URL pública, espaço em disco e flags.

Ficam num módulo só para que /debug, /download-stream e /download apliquem exatamente as mesmas regras
(antes o /debug não validava a URL, o que permitia SSRF).
"""

from fastapi import HTTPException, Request

from app.config import RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS, TRUST_PROXY_HEADERS
from app.services.limits import RateLimiter
from app.services.storage import QuotaExceededError, ensure_work_quota
from app.services.urls import validate_public_url

RATE_LIMITER = RateLimiter(RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS)


def flag(value: str) -> bool:
    """Interpreta um campo de formulário booleano ("true", "1", "on", "yes"; maiúsculas não importam)."""
    return (value or "").strip().lower() in ("true", "1", "on", "yes")


def client_ip(request: Request) -> str:
    """IP do cliente. O X-Forwarded-For só é usado se TRUST_PROXY_HEADERS estiver ligado.

    Atrás de UM proxy confiável, a entrada mais à direita é a que o próprio proxy acrescentou; as da esquerda
    podem ter sido enviadas (e forjadas) pelo cliente.
    """
    if TRUST_PROXY_HEADERS:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def enforce_rate_limit(request: Request) -> None:
    """429 se o IP do cliente passou do limite de requisições da janela."""
    if not RATE_LIMITER.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Muitas requisições. Aguarde alguns instantes.")


def validate_target_url(raw_url: str) -> str:
    """Aceita só http/https público (bloqueia localhost, redes privadas e hosts que resolvem para elas)."""
    try:
        return validate_public_url(raw_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def ensure_disk_quota() -> None:
    """Recusa novos downloads com 503 (e não 500) quando a área temporária está cheia."""
    try:
        ensure_work_quota()
    except QuotaExceededError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def admit(request: Request, raw_url: str) -> str:
    """Rate limit + validação da URL. Devolve a URL validada."""
    enforce_rate_limit(request)
    return validate_target_url(raw_url)
