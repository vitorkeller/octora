"""Cookies informados pelo usuário: análise do formato e entrega por arquivo temporário."""

import glob
import os
import re
import time
import uuid
from urllib.parse import urlparse

from app.config import COOKIE_DIR


def cleanup_stale_cookie_files(max_age_seconds: int = 3600):
    """Remove arquivos de cookies temporários esquecidos (ex.: requisição interrompida)."""
    now = time.time()
    for path in glob.glob(os.path.join(COOKIE_DIR, "*.txt")):
        try:
            if now - os.path.getmtime(path) > max_age_seconds:
                os.remove(path)
        except OSError:
            pass


def ensure_cookie_file(profile: dict, url: str) -> None:
    """Grava o cookie informado em um arquivo Netscape temporário (0600), escopado ao domínio da URL.

    Motivo: com impersonate (curl_cffi), o yt-dlp NÃO envia cookies passados como cabeçalho; já cookies
    carregados de arquivo (domínio + path "/") são enviados tanto no urlopen quanto no extract_info.
    """
    cookie_header = (profile.get("headers") or {}).get("Cookie") or ""
    host = (urlparse(url).hostname or "").lower()
    if not cookie_header or not host or profile.get("cookie_file"):
        return
    is_ip = bool(re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host)) or ":" in host
    domain = host if is_ip else "." + (host[4:] if host.startswith("www.") else host)
    include_subdomains = "FALSE" if is_ip else "TRUE"
    lines = ["# Netscape HTTP Cookie File"]
    for pair in cookie_header.split(";"):
        name, sep, value = pair.strip().partition("=")
        name = re.sub(r"[\t\r\n]", "", name).strip()
        value = re.sub(r"[\t\r\n]", "", value).strip()
        if sep and name:
            lines.append(f"{domain}\t{include_subdomains}\t/\tFALSE\t0\t{name}\t{value}")
    if len(lines) == 1:
        return
    os.makedirs(COOKIE_DIR, mode=0o700, exist_ok=True)
    cleanup_stale_cookie_files()
    path = os.path.join(COOKIE_DIR, f"{uuid.uuid4().hex}.txt")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    profile["cookie_file"] = path
    if isinstance(profile.get("cookie_info"), dict):
        profile["cookie_info"]["delivery"] = f"arquivo de cookies temporário (escopo {domain})"


def remove_cookie_file(profile: dict) -> None:
    """Apaga o arquivo temporário de cookies do perfil (se houver); seguro chamar mais de uma vez."""
    path = profile.pop("cookie_file", None)
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


COOKIE_ATTRIBUTE_NAMES = {
    "path",
    "domain",
    "expires",
    "max-age",
    "secure",
    "httponly",
    "samesite",
    "version",
    "comment",
    "priority",
    "partitioned",
}


def analyze_cookie(cookie: str) -> tuple[dict, str]:
    """Valida o cookie informado e monta o cabeçalho utilizável (só pares nome=valor).

    Devolve (info, header_utilizavel). O info expõe apenas nomes e contagens, nunca valores.
    """
    parts = [p.strip() for p in (cookie or "").split(";") if p.strip()]
    pairs: list[str] = []
    names: list[str] = []
    attributes: list[str] = []
    malformed = 0
    for part in parts:
        name = part.split("=", 1)[0].strip() if "=" in part else part.strip()
        if name.lower() in COOKIE_ATTRIBUTE_NAMES:
            attributes.append(name)
        elif "=" in part and name:
            pairs.append(part)
            names.append(name[:40])
        else:
            malformed += 1
    lowered = [n.lower() for n in names]
    info = {
        "provided": bool(parts),
        "pairs": len(parts),
        "valid_pairs": len(names),
        "malformed": malformed,
        "attributes_ignored": attributes[:10],
        "names": names[:20],
        "has_cf_clearance": "cf_clearance" in lowered,
        "has_cf_bm": "__cf_bm" in lowered,
    }
    return info, "; ".join(pairs)


def describe_cookie_info(info: dict | None, custom_user_agent: bool) -> str:
    """Linha de log sobre o cookie informado: apenas formato e nomes, nunca valores."""
    info = info or {}
    if not info.get("provided"):
        return f"[COOKIE_INFO] nenhum cookie informado | user_agent_customizado={'sim' if custom_user_agent else 'não'}"
    names = ", ".join(info.get("names") or []) or "nenhum"
    return (
        f"[COOKIE_INFO] pares={info.get('pairs')} | validos(nome=valor)={info.get('valid_pairs')} | "
        f"malformados(descartados)={info.get('malformed')} | atributos_ignorados={info.get('attributes_ignored') or []} | "
        f"nomes=[{names}] | cf_clearance={'sim' if info.get('has_cf_clearance') else 'não'} | "
        f"entrega={info.get('delivery') or 'cabeçalho HTTP'} | user_agent_customizado={'sim' if custom_user_agent else 'não'}"
    )
