"""Diagnóstico HTTP: requisições detalhadas, desafios/bloqueios e registro de tentativas."""

import contextlib
import html as html_lib
import io
import re
import time
from http import HTTPStatus
from urllib.parse import urlparse

import yt_dlp

from app.config import (
    BLOCK_STATUSES,
    MAX_ERROR_BODY_BYTES,
    MAX_HEADER_VARIANTS,
    MAX_RECORDED_ATTEMPTS,
    RESPONSE_HEADER_PREFIXES,
    RESPONSE_HEADER_WHITELIST,
)
from app.services.urls import redact_url

_BLOCK_BODY_MARKERS = (
    (
        "cloudflare_challenge",
        (
            "just a moment",
            "cf-chl",
            "challenge-platform",
            "cf-browser-verification",
            "attention required! | cloudflare",
            "enable javascript and cookies to continue",
        ),
    ),
    ("ddos_guard", ("ddos-guard", "ddos guard")),
    ("sucuri", ("sucuri website firewall", "sucuri.net")),
    ("datadome", ("datadome",)),
    ("perimeterx", ("perimeterx", "px-captcha", "_pxhd")),
    ("akamai", ("errors.edgesuite.net", "akamaighost")),
    ("captcha", ("captcha",)),
)


BLOCK_HINT_LABELS = {
    "cloudflare_challenge": "desafio de verificação do Cloudflare (JavaScript/CAPTCHA)",
    "cloudflare_bloqueio": "bloqueio por regra de acesso do Cloudflare (WAF)",
    "ddos_guard": "proteção DDoS-Guard",
    "sucuri": "firewall Sucuri",
    "datadome": "proteção anti-bot DataDome",
    "perimeterx": "proteção anti-bot PerimeterX",
    "akamai": "bloqueio de borda Akamai",
    "captcha": "página com CAPTCHA",
}


def _cookie_label(headers: dict) -> str:
    """Informa apenas se há cookie e quantos pares, nunca o valor."""
    cookie = ((headers or {}).get("Cookie") or "").strip()
    if not cookie:
        return "não"
    pairs = [p for p in cookie.split(";") if p.strip()]
    return f"sim ({len(pairs)} par(es), valor oculto)"


def describe_sent_headers(headers: dict, impersonate_client: str | None) -> str:
    """Resume os cabeçalhos relevantes enviados, sem expor cookies/tokens."""
    headers = headers or {}
    referer = redact_url(headers["Referer"]) if headers.get("Referer") else "ausente"
    return (
        f"Referer={referer} | Origin={headers.get('Origin') or 'ausente'} | "
        f"Cookie={_cookie_label(headers)} | UA={(headers.get('User-Agent') or 'N/A')[:90]} | "
        f"impersonate={impersonate_client or 'nenhum'}"
    )


def status_phrase(status) -> str:
    try:
        return HTTPStatus(int(status)).phrase
    except Exception:
        return ""


def _select_response_headers(headers) -> dict:
    """Seleciona só cabeçalhos de resposta úteis ao diagnóstico; Set-Cookie vira apenas os nomes."""
    selected: dict = {}
    if not headers:
        return selected
    try:
        items = list(headers.items())
    except Exception:
        return selected
    cookie_names: list[str] = []
    for key, value in items:
        k = str(key).lower()
        v = str(value)
        if k == "set-cookie":
            name = v.split("=", 1)[0].strip()[:40]
            if name and name not in cookie_names:
                cookie_names.append(name)
            continue
        if k in RESPONSE_HEADER_WHITELIST or k.startswith(RESPONSE_HEADER_PREFIXES):
            selected[k] = redact_url(v, 160) if k == "location" else v[:160]
    if cookie_names:
        selected["set-cookie(nomes)"] = ",".join(cookie_names[:8])
    return selected


def _detect_block_hint(status, selected_headers: dict, body: str) -> str | None:
    """Indica (sem garantia) se a resposta parece ser desafio/bloqueio de uma proteção conhecida."""
    if not status or int(status) < 400:
        return None
    h = {k.lower(): str(v) for k, v in (selected_headers or {}).items()}
    if h.get("cf-mitigated", "").lower() == "challenge":
        return "cloudflare_challenge"
    low = (body or "").lower()
    for name, markers in _BLOCK_BODY_MARKERS:
        if any(m in low for m in markers):
            return name
    server = h.get("server", "").lower()
    if "cloudflare" in server and int(status) in (403, 429, 503):
        return "cloudflare_bloqueio"
    if "ddos-guard" in server:
        return "ddos_guard"
    if "akamai" in server and int(status) in BLOCK_STATUSES:
        return "akamai"
    if h.get("www-authenticate"):
        scheme = (h["www-authenticate"].split() or ["?"])[0]
        return f"http_auth({scheme})"
    return None


def block_hint_label(hint: str | None) -> str:
    if not hint:
        return ""
    if hint.startswith("http_auth("):
        return f"autenticação HTTP exigida (WWW-Authenticate: {hint[10:-1]})"
    return BLOCK_HINT_LABELS.get(hint, hint)


def _extract_html_title(body: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", (body or "")[:8192], re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    title = re.sub(r"\s+", " ", html_lib.unescape(match.group(1))).strip()
    return title[:80] or None


def _analyze_challenge_body(body: str, resp_headers: dict) -> dict | None:
    """Identifica o tipo de desafio (ex.: Cloudflare managed/interactive) sem guardar tokens da página."""
    low = (body or "").lower()
    markers = ("cf-chl", "challenge-platform", "just a moment", "_cf_chl_opt", "turnstile")
    mitigated = (resp_headers or {}).get("cf-mitigated", "").lower() == "challenge"
    if not mitigated and not any(m in low for m in markers):
        return None
    info: dict = {"cf_mitigated": mitigated}
    match = re.search(r"cType\s*:\s*['\"]([A-Za-z_-]{1,30})['\"]", body or "")
    if match:
        info["type"] = match.group(1)
    match = re.search(r"cZone\s*:\s*['\"]([A-Za-z0-9.-]{1,100})['\"]", body or "")
    if match:
        info["zone"] = match.group(1)
    info["turnstile"] = "turnstile" in low
    info["requires_js"] = (
        "enable javascript" in low or "challenge-platform" in low or "_cf_chl_opt" in low or "<noscript" in low
    )
    return info


# Mensagens do yt-dlp que indicam falha do EXTRATOR (página/player não reconhecidos), e não da rede.
EXTRACTOR_ERROR_MARKERS = (
    "unable to extract",
    "unsupported url",
    "extractorerror",
    "no video formats found",
    "requested format is not available",
    "failed to parse json",
)


def describe_no_response(kind: str | None) -> str:
    """Texto para falhas sem status HTTP, sem chamar de "rede" um erro que foi do extrator."""
    if kind == "extrator":
        return "falha do extrator (não foi erro de rede)"
    return f"sem resposta HTTP ({kind or 'erro'})"


def _classify_network_error(text: str) -> str:
    low = (text or "").lower()
    if any(marker in low for marker in EXTRACTOR_ERROR_MARKERS):
        return "extrator"
    if "timed out" in low or "timeout" in low:
        return "timeout"
    if any(
        k in low
        for k in (
            "name or service not known",
            "getaddrinfo",
            "temporary failure in name resolution",
            "nodename nor servname",
            "could not resolve host",
        )
    ):
        return "dns"
    if "ssl" in low or "certificate" in low:
        return "ssl"
    if any(
        k in low
        for k in (
            "connection refused",
            "connection reset",
            "connection aborted",
            "remote end closed",
            "could not connect",
        )
    ):
        return "conexao"
    return "rede"


def _find_http_error(exc: BaseException | None):
    """Procura, na cadeia de exceções (inclusive exc_info do yt-dlp), o erro HTTP original."""
    seen: set[int] = set()
    stack = [exc]
    while stack:
        cur = stack.pop()
        if cur is None or id(cur) in seen:
            continue
        seen.add(id(cur))
        resp = getattr(cur, "response", None)
        status = getattr(cur, "status", None)
        if status is None and resp is not None:
            status = getattr(resp, "status", None)
        if status is None:
            status = getattr(cur, "code", None)
        if isinstance(status, int) and not isinstance(status, bool):
            return cur
        exc_info = getattr(cur, "exc_info", None)
        if isinstance(exc_info, tuple) and len(exc_info) > 1:
            stack.append(exc_info[1])
        stack.append(getattr(cur, "__cause__", None))
        stack.append(getattr(cur, "__context__", None))
    return None


def build_http_failure_info(exc: BaseException, elapsed_ms: int | None) -> dict:
    """Extrai de uma exceção o status, URL final, cabeçalhos úteis e indícios de bloqueio."""
    info: dict = {
        "ok": False,
        "status": None,
        "reason": "",
        "final_url": None,
        "elapsed_ms": elapsed_ms,
        "resp_headers": {},
        "block_hint": None,
        "title": None,
        "network_kind": None,
        "content_type": "",
        "challenge": None,
        "error": f"{type(exc).__name__}: {exc}",
    }
    http_err = _find_http_error(exc)
    if http_err is None:
        match = re.search(r"HTTP Error (\d{3})", str(exc))
        if match:
            info["status"] = int(match.group(1))
        else:
            info["network_kind"] = _classify_network_error(str(exc))
        return info

    resp = getattr(http_err, "response", None)
    status = getattr(http_err, "status", None)
    if status is None and resp is not None:
        status = getattr(resp, "status", None)
    if status is None:
        status = getattr(http_err, "code", None)
    info["status"] = int(status)
    info["reason"] = str(getattr(http_err, "reason", "") or "")

    headers = getattr(resp, "headers", None) if resp is not None else None
    if headers is None:
        headers = getattr(http_err, "headers", None)
    info["resp_headers"] = _select_response_headers(headers)
    info["content_type"] = info["resp_headers"].get("content-type", "")

    final_url = (getattr(resp, "url", None) if resp is not None else None) or getattr(http_err, "url", None)
    if not final_url:
        final_url = getattr(http_err, "filename", None)
    info["final_url"] = str(final_url) if final_url else None

    body = b""
    for source in (resp, http_err):
        if source is not None and hasattr(source, "read"):
            try:
                body = source.read(MAX_ERROR_BODY_BYTES) or b""
                break
            except Exception:
                continue
    body_text = body.decode("utf-8", errors="ignore") if isinstance(body, (bytes, bytearray)) else ""
    info["title"] = _extract_html_title(body_text)
    info["block_hint"] = _detect_block_hint(info["status"], info["resp_headers"], body_text)
    if info["status"] >= 400:
        info["challenge"] = _analyze_challenge_body(body_text, info["resp_headers"])
    return info


def build_source_failure(source: dict, source_url: str, http_info: dict, error: str) -> dict:
    """Registro (sem dados sensíveis) de uma fonte que falhou, usado no diagnóstico final."""
    return {
        "url": redact_url(source_url),
        "kind": source.get("kind"),
        "status": http_info.get("status"),
        "error": error[:300],
        "block_hint": http_info.get("block_hint"),
        "network_kind": http_info.get("network_kind"),
    }


class HttpFetchError(Exception):
    """Falha de uma requisição de inspeção, carregando os detalhes já extraídos (status, cabeçalhos...)."""

    def __init__(self, info: dict):
        self.info = info
        super().__init__(info.get("error") or "falha HTTP")


def fetch_text_detailed(
    url: str,
    headers: dict,
    impersonate_target=None,
    max_bytes: int = 524288,
    cookie_file: str | None = None,
) -> dict:
    """Baixa até max_bytes de texto via yt-dlp e devolve texto + detalhes da resposta.

    Em falha levanta HttpFetchError com status, URL final, cabeçalhos úteis e tempo de resposta.
    """
    headers = dict(headers or {})
    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 12,
        "http_headers": headers,
    }
    if impersonate_target is not None:
        opts["impersonate"] = impersonate_target
    if cookie_file and headers.get("Cookie"):
        opts["cookiefile"] = cookie_file
        headers.pop("Cookie", None)

    started = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            # O yt-dlp move o header Cookie de http_headers para uma lista interna e só o aplica (escopado ao
            # domínio) dentro de extract_info. Como aqui usamos urlopen direto, aplicamos o cookie manualmente.
            apply_cookies = getattr(ydl, "_apply_header_cookies", None)
            if callable(apply_cookies) and not opts.get("cookiefile"):
                with contextlib.suppress(Exception):  # método interno do yt-dlp: se mudar, seguimos sem o cookie
                    apply_cookies(url)
            resp = ydl.urlopen(url)
            if not resp:
                return {
                    "ok": True,
                    "text": "",
                    "content_type": "",
                    "status": None,
                    "final_url": url,
                    "elapsed_ms": elapsed(),
                    "resp_headers": {},
                }
            status = getattr(resp, "status", None) or getattr(resp, "code", None)
            final_url = getattr(resp, "url", None) or url
            resp_headers = _select_response_headers(getattr(resp, "headers", None))
            ctype = ""
            try:
                ctype = (resp.headers.get("Content-Type") or "").lower()
            except Exception:
                ctype = ""
            if any(t in ctype for t in ("video/", "audio/", "image/")):
                text = ""
            else:
                text = resp.read(max_bytes).decode("utf-8", errors="ignore")
            return {
                "ok": True,
                "text": text,
                "content_type": ctype,
                "status": status,
                "final_url": str(final_url),
                "elapsed_ms": elapsed(),
                "resp_headers": resp_headers,
            }
    except Exception as exc:
        raise HttpFetchError(build_http_failure_info(exc, elapsed())) from exc


def headers_for_variant(base_headers: dict, variant: dict) -> dict:
    """Aplica uma variação explícita de Referer/Origin sobre os cabeçalhos base (cookie e UA são mantidos)."""
    headers = dict(base_headers or {})
    headers.pop("Referer", None)
    headers.pop("Origin", None)
    referer = variant.get("referer") or ""
    if referer:
        headers["Referer"] = referer
        if not variant.get("drop_origin"):
            parsed = urlparse(referer)
            if parsed.scheme and parsed.netloc:
                headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"
    return headers


def build_page_header_variants(page_url: str, base_referer: str) -> list[dict]:
    """Lista ordenada e finita de variações simples de Referer/Origin para a página raiz."""
    parsed = urlparse(page_url)
    root = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
    raw = [("padrao", base_referer, False)]
    if base_referer:
        raw.append(("sem_origin", base_referer, True))
    if root:
        raw.append(("referer_raiz", root, False))
        raw.append(("referer_raiz_sem_origin", root, True))
    raw.append(("sem_referer", "", True))

    variants, seen = [], set()
    for name, referer, drop_origin in raw:
        key = (referer, drop_origin or not referer)
        if key in seen:
            continue
        seen.add(key)
        variants.append({"name": name, "referer": referer, "drop_origin": drop_origin})
    return variants[:MAX_HEADER_VARIANTS]


def _referer_mode(referer: str, target_url: str, custom_referer: str) -> str:
    if not referer:
        return "nenhum"
    parsed = urlparse(referer)
    if parsed.scheme and parsed.netloc and (parsed.path or "/") == "/" and not parsed.query:
        return "raiz do domínio"
    if referer == target_url:
        return "própria URL (padrão)"
    if custom_referer and referer == custom_referer:
        return "customizado"
    return "outra página"


def new_attempt_record(
    url: str,
    depth: int,
    kind: str,
    label: str,
    headers: dict,
    impersonate_client: str | None,
    outcome: dict,
    custom_referer: str = "",
) -> dict:
    """Registro compacto (sem valores sensíveis) de uma requisição de inspeção."""
    final_url = outcome.get("final_url")
    referer = (headers or {}).get("Referer") or ""
    redirected = bool(final_url and final_url.rstrip("/") != url.rstrip("/"))
    return {
        "tipo": kind,
        "label": label,
        "depth": depth,
        "url": redact_url(url),
        "ok": bool(outcome.get("ok")),
        "status": outcome.get("status"),
        "reason": outcome.get("reason") or status_phrase(outcome.get("status")),
        "final_url": redact_url(final_url) if final_url else None,
        "redirected": redirected,
        "elapsed_ms": outcome.get("elapsed_ms"),
        "referer": redact_url(referer) if referer else None,
        "referer_mode": _referer_mode(referer, url, custom_referer),
        "origin": (headers or {}).get("Origin"),
        "cookie": bool((headers or {}).get("Cookie")),
        "cookie_label": _cookie_label(headers),
        "user_agent": ((headers or {}).get("User-Agent") or "")[:120],
        "impersonate": impersonate_client or "nenhum",
        "resp_headers": outcome.get("resp_headers") or {},
        "content_type": outcome.get("content_type") or "",
        "block_hint": outcome.get("block_hint"),
        "challenge": outcome.get("challenge"),
        "title": outcome.get("title"),
        "network_kind": outcome.get("network_kind"),
        "error": None if outcome.get("ok") else (outcome.get("error") or "")[:300],
    }


def _describe_challenge(challenge: dict) -> str:
    return (
        f"desafio(tipo={challenge.get('type') or 'desconhecido'}, turnstile={'sim' if challenge.get('turnstile') else 'não'}, "
        f"exige_js={'sim' if challenge.get('requires_js') else 'não'}, zona={challenge.get('zone') or 'N/A'})"
    )


def _log_http_attempt(log_buf: io.StringIO, rec: dict, index: int | None = None, total: int | None = None):
    """Escreve no log uma tentativa HTTP: resultado, URL final, tempo e cabeçalhos enviados."""
    pos = f" #{index}/{total}" if index and total else ""
    if rec.get("status"):
        phrase = f" {rec['reason']}" if rec.get("reason") else ""
        outcome = f"HTTP {rec['status']}{phrase}"
    else:
        outcome = describe_no_response(rec.get("network_kind"))
    parts = [
        f"[HTTP_ATTEMPT depth={rec['depth']} tipo={rec['tipo']} variante={rec['label']}{pos}] "
        f"GET {rec['url']} -> {outcome}",
        f"tempo={rec.get('elapsed_ms')}ms",
    ]
    if rec.get("final_url"):
        parts.append(f"final_url={rec['final_url']}{' (redirecionado)' if rec.get('redirected') else ''}")
    parts.append(
        f"enviado: Referer={rec.get('referer') or 'ausente'} ({rec['referer_mode']}) | "
        f"Origin={rec.get('origin') or 'ausente'} | Cookie={rec['cookie_label']} | "
        f"UA={rec['user_agent'][:90]} | impersonate={rec['impersonate']}"
    )
    log_buf.write(" | ".join(parts) + "\n")

    bits = []
    if rec.get("resp_headers"):
        bits.append("; ".join(f"{k}={v}" for k, v in rec["resp_headers"].items()))
    if rec.get("title"):
        bits.append(f'titulo_resposta="{rec["title"]}"')
    if rec.get("block_hint"):
        bits.append(f"indicio={rec['block_hint']} ({block_hint_label(rec['block_hint'])})")
    if rec.get("challenge"):
        bits.append(_describe_challenge(rec["challenge"]))
    if bits:
        log_buf.write("[HTTP_RESPONSE] " + " | ".join(bits) + "\n")


def store_attempt(result: dict, log_buf: io.StringIO, rec: dict, index: int | None = None, total: int | None = None):
    if len(result["attempts"]) < MAX_RECORDED_ATTEMPTS:
        result["attempts"].append(rec)
    _log_http_attempt(log_buf, rec, index, total)


def log_http_detail(log_buf: io.StringIO, tag: str, source_url: str, kind: str | None, info: dict):
    """Detalha uma falha HTTP ocorrida dentro do yt-dlp (extração/download)."""
    if not info.get("status") and not info.get("network_kind"):
        return
    outcome = (
        f"HTTP {info['status']} {status_phrase(info['status'])}".strip()
        if info.get("status")
        else describe_no_response(info.get("network_kind"))
    )
    parts = [f"[{tag}] fonte={redact_url(source_url)} tipo={kind or 'fonte'} -> {outcome}"]
    if info.get("elapsed_ms") is not None:
        parts.append(f"tempo={info['elapsed_ms']}ms")
    if info.get("final_url"):
        parts.append(f"final_url={redact_url(info['final_url'])}")
    if info.get("resp_headers"):
        parts.append("resp: " + "; ".join(f"{k}={v}" for k, v in info["resp_headers"].items()))
    if info.get("title"):
        parts.append(f'titulo_resposta="{info["title"]}"')
    if info.get("block_hint"):
        parts.append(f"indicio={info['block_hint']} ({block_hint_label(info['block_hint'])})")
    if info.get("challenge"):
        parts.append(_describe_challenge(info["challenge"]))
    log_buf.write(" | ".join(parts) + "\n")
