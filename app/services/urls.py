"""Utilitários de URL: ocultar dados sensíveis, comparar hosts e reconhecer URLs de mídia."""

import html as html_lib
import ipaddress
import socket
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse

from app.config import MEDIA_EXTENSIONS, SENSITIVE_QUERY_KEY_RE


def redact_url(value, max_len: int = 300) -> str:
    """Mascara credenciais e valores sensíveis da query string antes de exibir uma URL nos logs."""
    text = str(value or "")
    try:
        parsed = urlparse(text)
        netloc = parsed.netloc
        if parsed.username or parsed.password:
            netloc = parsed.hostname or ""
            if parsed.port:
                netloc += f":{parsed.port}"
        query = parsed.query
        if query:
            pairs = parse_qsl(query, keep_blank_values=True)
            query = urlencode(
                [(k, "***" if SENSITIVE_QUERY_KEY_RE.search(k) else v) for k, v in pairs],
                safe="*",
            )
        text = parsed._replace(netloc=netloc, query=query).geturl()
    except ValueError:
        pass  # URL malformada: mostra o texto como veio (já limitado em tamanho)
    return text if len(text) <= max_len else text[: max_len - 3] + "..."


def normalize_candidate_url(raw_url: str, base_url: str) -> str | None:
    """Normaliza uma referência encontrada no HTML sem aceitar esquemas não HTTP(S)."""
    value = html_lib.unescape(str(raw_url or "").strip())
    value = (
        value.replace("\\/", "/")
        .replace("\\u0026", "&")
        .replace("\\x26", "&")
        .replace("\\u003d", "=")
        .strip(" \t\r\n\"'`;,)")
    )
    if not value or value.startswith("#") or value.lower().startswith(("javascript:", "data:", "blob:", "mailto:")):
        return None
    if value.startswith("//"):
        scheme = urlparse(base_url).scheme or "https"
        value = f"{scheme}:{value}"
    absolute = urljoin(base_url, value)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return absolute


def looks_like_media_url(url: str) -> bool:
    path = (urlparse(url).path or "").lower()
    return path.endswith(MEDIA_EXTENSIONS)


def looks_like_player_endpoint(url: str) -> bool:
    """Reconhece endpoints prováveis de player mesmo sem extensão de mídia."""
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    query_keys = {key.lower() for key, _ in parse_qsl(parsed.query, keep_blank_values=True)}
    path_context = any(part in path for part in ("/player/", "/embed/", "/stream/", "/media/", "/video/"))
    query_context = bool(
        query_keys.intersection({"data", "file", "src", "source", "stream", "video", "playlist", "manifest", "id", "q"})
    )
    endpoint_ext = path.endswith((".php", ".asp", ".aspx", ".jsp", ".cgi", ".json"))
    return bool(path_context and (endpoint_ext or query_context) or endpoint_ext and query_context)


def inherit_player_data_parameter(candidate_url: str, page_url: str) -> str:
    """Completa data= vazio/ausente com o identificador da própria página de player."""
    candidate = urlparse(candidate_url)
    page = urlparse(page_url)
    if not same_site_host(candidate.hostname or "", page.hostname or ""):
        return candidate_url
    if not (candidate.path or "").lower().endswith((".php", ".asp", ".aspx", ".jsp", ".cgi")):
        return candidate_url
    page_params = dict(parse_qsl(page.query, keep_blank_values=True))
    page_data = page_params.get("data")
    if not page_data:
        return candidate_url
    pairs = parse_qsl(candidate.query, keep_blank_values=True)
    data_found = False
    updated = []
    for key, value in pairs:
        if key.lower() == "data":
            data_found = True
            updated.append((key, value or page_data))
        else:
            updated.append((key, value))
    if not data_found:
        updated.append(("data", page_data))
    return candidate._replace(query=urlencode(updated, doseq=True)).geturl()


def same_site_host(host_a: str, host_b: str) -> bool:
    """Compara hostnames por limites de subdomínio, sem confundir domínios parecidos."""
    a = (host_a or "").lower().strip(".")
    b = (host_b or "").lower().strip(".")
    return bool(a and b and (a == b or a.endswith("." + b) or b.endswith("." + a)))


def media_identity(raw_url) -> str:
    """Identidade estável de uma mídia: host + caminho (ignora query/fragmento e esquema)."""
    try:
        parsed = urlparse(str(raw_url))
    except Exception:
        return str(raw_url)
    return f"{(parsed.hostname or '').lower()}{unquote(parsed.path or '')}".rstrip("/")


def is_forbidden_ip(addr_str: str) -> bool:
    """True se o endereço IP (IPv4 ou IPv6) não for um destino público na Internet.

    Usa `is_global` (e não só is_private/is_loopback) para também recusar faixas como 100.64.0.0/10 (CGNAT) e
    endereços IPv6 que embrulham um IPv4 interno (::ffff:127.0.0.1).
    """
    ip = ipaddress.ip_address(addr_str.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


def validate_public_url(raw_url: str) -> str:
    """Valida esquema http/https, hostname e a resolução de DNS contra alvos internos (SSRF).

    Limitações conhecidas: o yt-dlp resolve o DNS de novo ao baixar (DNS rebinding) e segue redirecionamentos por
    conta própria; esta checagem reduz o risco, mas não substitui isolamento de rede no servidor.
    """
    parsed = urlparse(str(raw_url or "").strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Apenas URLs http:// ou https:// são permitidas.")
    if parsed.username or parsed.password:
        raise ValueError("URLs com credenciais embutidas não são permitidas.")
    host = (parsed.hostname or "").strip().rstrip(".")
    if not host:
        raise ValueError("URL sem hostname válido.")
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Acesso a localhost não é permitido.")

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None  # não é um IP literal: o host será resolvido pelo DNS abaixo
    if literal_ip is not None:
        if is_forbidden_ip(str(literal_ip)):
            raise ValueError("Endereço IP interno ou reservado não é permitido.")
        return parsed.geturl()

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Não foi possível resolver o host '{host}'.") from exc

    if not addr_info:
        raise ValueError(f"Nenhum endereço encontrado para o host '{host}'.")

    for *_head, sockaddr in addr_info:
        ip_str = str(sockaddr[0])
        if is_forbidden_ip(ip_str):
            raise ValueError(f"Host '{host}' resolve para endereço restrito ({ip_str}).")

    return parsed.geturl()


def is_safe_public_url(raw_url: str) -> bool:
    """Versão booleana de validate_public_url para filtrar candidatos em inspeção HTML."""
    try:
        validate_public_url(raw_url)
        return True
    except ValueError:
        return False
