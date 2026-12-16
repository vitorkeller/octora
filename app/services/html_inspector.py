"""Inspeção estática de páginas HTML: embeds, manifestos HLS/DASH e mídias candidatas."""

import base64
import binascii
import html as html_lib
import io
import re
import time
from urllib.parse import unquote, urljoin, urlparse

from app.config import (
    BLOCK_STATUSES,
    HEADER_VARIANT_DELAY_SECONDS,
    MAX_INSPECT_DEPTH,
    MAX_INSPECT_PAGES,
    MAX_MANIFEST_BYTES,
    MAX_MANIFEST_PROBES,
    MAX_PLAYER_PAGE_BYTES,
    MEDIA_EXTENSIONS,
)
from app.services.http_diagnostics import (
    HttpFetchError,
    build_page_header_variants,
    fetch_text_detailed,
    headers_for_variant,
    new_attempt_record,
    store_attempt,
)
from app.services.images import extract_page_images
from app.services.profiles import build_source_profile
from app.services.urls import (
    inherit_player_data_parameter,
    is_safe_public_url,
    looks_like_media_url,
    looks_like_player_endpoint,
    normalize_candidate_url,
    redact_url,
    same_site_host,
)


def _decode_base64_text(value: str) -> str | None:
    """Decodifica texto Base64 de forma conservadora, sem executar JavaScript."""
    token = re.sub(r"\s+", "", str(value or ""))
    if len(token) < 12 or not re.fullmatch(r"[A-Za-z0-9_+/=-]+", token):
        return None
    token = token.replace("-", "+").replace("_", "/")
    token += "=" * ((-len(token)) % 4)
    try:
        decoded = base64.b64decode(token, validate=False).decode("utf-8", errors="strict")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if not decoded or any(ord(ch) < 9 or (13 < ord(ch) < 32) for ch in decoded):
        return None
    return decoded.strip()


def _extract_page_references(page_url: str, page_html: str, content_type: str = "") -> dict:
    """Extrai referências de HTML e também de arquivos JavaScript externos, sem executar código."""
    found = {
        "iframes": [],
        "media": [],
        "embed_hints": [],
        "player_hints": [],
        "probe_hints": [],
        "script_hints": [],
        "script_snippets": [],
    }

    def add(target: str, raw: str, base: str, force_media: bool = False):
        raw_text = html_lib.unescape(str(raw or "")).strip()
        if re.fullmatch(r"(?:video|audio|application|image|text)/[a-z0-9.+-]+", raw_text, re.IGNORECASE):
            return
        normalized = normalize_candidate_url(raw_text, base)
        if not normalized or not is_safe_public_url(normalized):
            return
        if looks_like_player_endpoint(normalized):
            normalized = inherit_player_data_parameter(normalized, base)
        if not is_safe_public_url(normalized):
            return
        if force_media or looks_like_media_url(normalized):
            if normalized not in found["media"]:
                found["media"].append(normalized)
        elif target and normalized not in found[target]:
            found[target].append(normalized)

    normalized_html = page_html.replace("\\/", "/").replace("\\u0026", "&").replace("\\x26", "&")
    normalized_html = re.sub(
        r"\\x([0-9a-fA-F]{2})",
        lambda m: chr(int(m.group(1), 16)),
        normalized_html,
    )
    normalized_html = re.sub(
        r"\\u([0-9a-fA-F]{4})",
        lambda m: chr(int(m.group(1), 16)),
        normalized_html,
    )

    tag_re = re.compile(r"<([a-z][\w:-]*)\b([^>]*)>", re.IGNORECASE | re.DOTALL)
    attr_re = re.compile(r"""([:\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
    media_attrs = {
        "src",
        "data-src",
        "data-file",
        "data-url",
        "data-video",
        "data-stream",
        "data-hls",
        "data-embed",
        "data-player",
    }
    for tag_match in tag_re.finditer(normalized_html):
        tag = tag_match.group(1).lower()
        attrs = {}
        for attr_match in attr_re.finditer(tag_match.group(2)):
            key = attr_match.group(1).lower()
            value = next((v for v in attr_match.groups()[1:] if v is not None), "")
            attrs[key] = value

        if tag == "script" and attrs.get("src"):
            script_src = attrs["src"].strip()
            src_lower = script_src.lower()
            blocked = ("google-analytics", "googletagmanager", "doubleclick", "adsystem", "facebook.net")
            player_context = any(k in src_lower for k in ("player", "video", "jwplayer", "hls", "source", "stream"))
            page_is_player = any(k in (urlparse(page_url).path or "").lower() for k in ("/player/", "/embed/"))
            if not any(k in src_lower for k in blocked) and (player_context or page_is_player):
                add("script_hints", script_src, page_url)
            continue

        for key in media_attrs:
            raw = attrs.get(key)
            if not raw:
                continue
            if (tag in ("iframe", "embed") and key in ("src", "data-src", "data-url")) or key in {
                "data-embed",
                "data-player",
            }:
                add("embed_hints", raw, page_url)
                add("player_hints", raw, page_url)
            elif tag in ("video", "source") or key in {"data-file", "data-video", "data-stream", "data-hls"}:
                add("media", raw, page_url, force_media=True)
            elif key in {"src", "data-src", "data-url"}:
                normalized_attr = normalize_candidate_url(raw, page_url)
                if normalized_attr and looks_like_player_endpoint(normalized_attr):
                    add("probe_hints", raw, page_url)
                else:
                    add("player_hints", raw, page_url)

    scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", normalized_html, flags=re.IGNORECASE | re.DOTALL)
    page_path = (urlparse(page_url).path or "").lower()
    is_javascript_resource = (
        ".javascript" in (content_type or "").lower()
        or "ecmascript" in (content_type or "").lower()
        or re.search(r"\.m?js$", page_path) is not None
    )
    if is_javascript_resource and normalized_html.strip():
        scripts.append(normalized_html)

    field_re = re.compile(
        r"""(?P<key>[\"']?(?:file|src|url|header_url|video|video_url|stream_url|source|source_url|sources|hls_url|dash_url|playlist_url|hls|mp4|stream|embedUrl|playlist|manifest|videoUrl)[\"']?)\s*[:=]\s*[\"'`](?P<value>[^\"'`<>]{5,4096})[\"'`]""",
        re.IGNORECASE,
    )
    atob_re = re.compile(r"""(?:window\s*\.\s*)?atob\s*\(\s*([\"'`])([A-Za-z0-9_+/=-]{12,})\1\s*\)""", re.IGNORECASE)
    percent_re = re.compile(
        r"""(?:decodeURIComponent|unescape)\s*\(\s*([\"'`])([^\"'`]{8,4096})\1\s*\)""", re.IGNORECASE
    )
    raw_url_re = re.compile(
        r"""(?:(?:https?:)?//|/|\.\./|\.\/)[^\s\"'<>\\`]+?(?:\.m3u8|\.mpd|\.mp4|\.webm|\.mkv|\.mov|\.m4v)(?:\?[^\s\"'<>\\`]*)?""",
        re.IGNORECASE,
    )
    player_src_call_re = re.compile(
        r"(?:\.src|\bsrc)\s*\(\s*([\"'`])([^\"'`<>]{5,4096})\1\s*\)",
        re.IGNORECASE,
    )
    js_url_re = re.compile(
        r"([\"'`])((?:(?:https?:)?//|/)[^\s\"'`<>]+?\.m?js(?:\?[^\s\"'`<>]*)?)\1",
        re.IGNORECASE,
    )
    player_endpoint_re = re.compile(
        r"([\"'`])((?:(?:https?:)?//|/|\./|\.\./)?[A-Za-z0-9_./-]+?\.(?:php|asp|aspx|jsp|cgi|json)(?:\?[^\s\"'`<>]*)?)\1",
        re.IGNORECASE,
    )

    def split_js_concat(expression: str) -> list[str] | None:
        parts, current = [], []
        quote, escaped, depth = None, False, 0
        for char in expression:
            if quote:
                current.append(char)
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                continue
            if char in ("'", '"', "`"):
                quote = char
                current.append(char)
            elif char == "(":
                depth += 1
                current.append(char)
            elif char == ")":
                depth = max(0, depth - 1)
                current.append(char)
            elif char == "+" and depth == 0:
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(char)
        if quote or depth != 0:
            return None
        parts.append("".join(current).strip())
        return parts

    def resolve_static_js_value(expression: str, variables: dict[str, str]) -> str | None:
        atoms = split_js_concat(expression)
        if not atoms:
            return None
        output = []
        origin = f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}"
        for atom in atoms:
            atom = atom.strip()
            if not atom:
                continue
            if len(atom) >= 2 and atom[0] == atom[-1] and atom[0] in ("'", '"', "`"):
                value = atom[1:-1]
                value = re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), value)
                value = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), value)
                output.append(value.replace("\\/", "/"))
            elif re.fullmatch(r"(?:(?:window|document)\s*\.\s*)?location\s*\.\s*origin", atom):
                output.append(origin)
            elif re.fullmatch(r"(?:(?:window|document)\s*\.\s*)?location\s*\.\s*href", atom):
                output.append(page_url)
            elif re.fullmatch(r"(?:(?:window|document)\s*\.\s*)?location\s*\.\s*host", atom):
                output.append(urlparse(page_url).netloc)
            elif re.fullmatch(r"(?:(?:window|document)\s*\.\s*)?location\s*\.\s*protocol", atom):
                output.append(f"{urlparse(page_url).scheme}:")
            elif re.fullmatch(r"\d+", atom):
                output.append(atom)
            else:
                fn_match = re.fullmatch(
                    r"""(?:window\s*\.\s*)?(atob|decodeURIComponent|unescape)\s*\(\s*(['"])(.*?)\2\s*\)""",
                    atom,
                    re.IGNORECASE,
                )
                if fn_match:
                    fn, arg = fn_match.group(1).lower(), fn_match.group(3)
                    if fn == "atob":
                        decoded = _decode_base64_text(arg)
                    else:
                        decoded = unquote(arg)
                    if decoded is None:
                        return None
                    output.append(decoded)
                elif re.fullmatch(r"[A-Za-z_$][\w$]*", atom) and atom in variables:
                    output.append(variables[atom])
                else:
                    return None
        value = "".join(output)
        return value[:4096] if value and len(value) <= 4096 else None

    for idx, script in enumerate(scripts):
        compact = re.sub(r"\s+", " ", script).strip()
        if not compact:
            continue
        lower = compact.lower()
        if any(
            word in lower
            for word in ("jwplayer", "videojs", "plyr", "m3u8", ".mp4", "sources", "embedurl", "manifest", "videourl")
        ):
            for keyword in ("jwplayer", "m3u8", ".mp4", "sources", "embedurl", "manifest", "videourl"):
                pos = lower.find(keyword)
                if pos >= 0:
                    snippet = f"[SCRIPT#{idx} @{keyword}] {compact[max(0, pos - 120) : min(len(compact), pos + 260)]}"
                    if snippet not in found["script_snippets"]:
                        found["script_snippets"].append(snippet)

        for match in field_re.finditer(script):
            key = match.group("key").strip("\\\"'`").lower()
            raw = match.group("value").strip()
            if key == "embedurl":
                add("embed_hints", raw, page_url)
                add("player_hints", raw, page_url)
            else:
                normalized_value = normalize_candidate_url(raw, page_url)
                if not normalized_value or not is_safe_public_url(normalized_value):
                    continue
                if looks_like_player_endpoint(normalized_value):
                    add("probe_hints", raw, page_url)
                elif looks_like_media_url(normalized_value):
                    add("media", raw, page_url, force_media=True)
                elif key in {
                    "file",
                    "hls",
                    "mp4",
                    "stream",
                    "playlist",
                    "manifest",
                    "videourl",
                    "video_url",
                    "stream_url",
                    "hls_url",
                    "dash_url",
                    "playlist_url",
                }:
                    raw_is_uri = raw.lstrip().startswith(("http://", "https://", "//", "/", "./", "../"))
                    if raw_is_uri:
                        add("probe_hints", raw, page_url)

        for match in player_src_call_re.finditer(script):
            raw = match.group(2).strip()
            normalized_src = normalize_candidate_url(raw, page_url)
            if not normalized_src or not is_safe_public_url(normalized_src):
                continue
            if looks_like_media_url(normalized_src):
                add("media", raw, page_url, force_media=True)
            elif looks_like_player_endpoint(normalized_src):
                add("probe_hints", raw, page_url)

        for match in player_endpoint_re.finditer(script):
            endpoint = normalize_candidate_url(match.group(2), page_url)
            if endpoint and is_safe_public_url(endpoint) and looks_like_player_endpoint(endpoint):
                add("probe_hints", match.group(2), page_url)

        for match in js_url_re.finditer(script):
            add("script_hints", match.group(2), page_url)

        if is_javascript_resource:
            compact_js = re.sub(r"\s+", " ", script).strip()
            for keyword in (
                "videojs",
                "sources",
                "source",
                "playlist",
                "m3u8",
                "mpd",
                "fetch(",
                "xmlhttprequest",
                "atob(",
                "decrypt",
            ):
                pos = compact_js.lower().find(keyword)
                if pos >= 0:
                    snippet = (
                        f"[JS_RESOURCE @{keyword}] {compact_js[max(0, pos - 100) : min(len(compact_js), pos + 260)]}"
                    )
                    if snippet not in found["script_snippets"]:
                        found["script_snippets"].append(snippet)

        for match in atob_re.finditer(script):
            decoded = _decode_base64_text(match.group(2))
            if decoded and re.search(r"\.(?:m3u8|mpd|mp4|webm|mkv|m4v)(?:$|[?#])", decoded, re.IGNORECASE):
                add("media", decoded, page_url, force_media=True)
                found["script_snippets"].append(f"[DECODED_BASE64#{idx}] {decoded[:500]}")

        for match in percent_re.finditer(script):
            try:
                decoded = unquote(match.group(2))
            except Exception:
                continue
            if re.search(r"\.(?:m3u8|mpd|mp4|webm|mkv|m4v)(?:$|[?#])", decoded, re.IGNORECASE):
                add("media", decoded, page_url, force_media=True)
                found["script_snippets"].append(f"[DECODED_PERCENT#{idx}] {decoded[:500]}")

        assignments = re.findall(
            r"\b(?:(?:var|let|const)\s+)?([A-Za-z_$][\w$]*)\s*=\s*([^;\n]{1,2048});",
            script,
            flags=re.IGNORECASE,
        )
        variables: dict[str, str] = {}
        for _ in range(min(6, len(assignments) + 1)):
            changed = False
            for var_name, expression in assignments:
                resolved = resolve_static_js_value(expression, variables)
                if resolved is not None and variables.get(var_name) != resolved:
                    variables[var_name] = resolved
                    changed = True
            if not changed:
                break
        for var_name, resolved in variables.items():
            has_media_extension = bool(re.search(r"\.(?:m3u8|mpd|mp4|webm|mkv|m4v)(?:$|[?#])", resolved, re.IGNORECASE))
            media_variable = bool(
                re.search(r"(?:video|media|stream|source|playlist|manifest|hls|dash|file|url)", var_name, re.IGNORECASE)
            )
            if has_media_extension:
                add("media", resolved, page_url, force_media=True)
                found["script_snippets"].append(f"[RESOLVED_JS_VAR#{idx} {var_name}] {resolved[:500]}")
            elif media_variable and looks_like_player_endpoint(urljoin(page_url, resolved)):
                add("probe_hints", resolved, page_url)
                found["script_snippets"].append(f"[RESOLVED_PLAYER_ENDPOINT#{idx} {var_name}] {resolved[:500]}")

        src_property_re = re.compile(r"\bsrc\s*:\s*(?P<expr>[^,\n}]{1,2048})[,}]", re.IGNORECASE)
        for match in src_property_re.finditer(script):
            resolved_src = resolve_static_js_value(match.group("expr"), variables)
            if not resolved_src:
                continue
            normalized_src = normalize_candidate_url(resolved_src, page_url)
            if not normalized_src or not is_safe_public_url(normalized_src):
                continue
            if looks_like_player_endpoint(normalized_src):
                add("probe_hints", resolved_src, page_url)
                found["script_snippets"].append(f"[RESOLVED_PLAYER_SRC#{idx}] {normalized_src[:500]}")
            elif looks_like_media_url(normalized_src):
                add("media", resolved_src, page_url, force_media=True)
                found["script_snippets"].append(f"[RESOLVED_MEDIA_SRC#{idx}] {normalized_src[:500]}")

    if not is_javascript_resource:
        for raw in raw_url_re.findall(normalized_html):
            add("media", raw, page_url, force_media=True)

    encoded_context_re = re.compile(
        r"(?:videoUrl|video_url|playlist|manifest|source|file|hls)[^;]{0,180}?([\"'`])([A-Za-z0-9_+/=-]{20,})\1",
        re.IGNORECASE,
    )
    for match in encoded_context_re.finditer(normalized_html):
        decoded = _decode_base64_text(match.group(2))
        if decoded and re.search(r"\.(?:m3u8|mpd|mp4|webm|mkv|m4v)(?:$|[?#])", decoded, re.IGNORECASE):
            add("media", decoded, page_url, force_media=True)
            found["script_snippets"].append(f"[DECODED_BASE64_CONTEXT] {decoded[:500]}")

    for key in found:
        found[key] = list(dict.fromkeys(found[key]))
    return found


def _classify_manifest_text(text: str, content_type: str = "") -> str | None:
    """Identifica HLS/DASH pelo corpo da resposta."""
    sample = (text or "").lstrip("\ufeff\x00\t\r\n ")[:8192]
    if not sample:
        return None
    if sample.startswith("#EXTM3U") or re.search(r"(?:^|\n)\s*#EXTM3U(?:\s|$)", sample):
        return "hls"
    if re.search(r"<(?:[A-Za-z_][\w.-]*:)?MPD\b", sample, re.IGNORECASE):
        return "dash"
    ctype = (content_type or "").lower()
    if "dash+xml" in ctype and "<" in sample and "MPD" in sample[:8192]:
        return "dash"
    return None


def _parse_hls_playlist(text: str, playlist_url: str) -> dict:
    """Extrai playlists-filhas e contabiliza segmentos sem baixar os segmentos."""
    variants = []
    segment_count = 0
    pending_variant = False
    encrypted = False
    for raw_line in (text or "").splitlines():
        line = raw_line.strip().lstrip("\ufeff")
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("#EXT-X-STREAM-INF:"):
            pending_variant = True
            continue
        if upper.startswith("#EXT-X-I-FRAME-STREAM-INF:") or upper.startswith("#EXT-X-MEDIA:"):
            uri_match = re.search(r"URI\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^,\s]+))", line, re.IGNORECASE)
            if uri_match:
                raw_uri = next((part for part in uri_match.groups() if part), "")
                absolute = normalize_candidate_url(raw_uri, playlist_url)
                if absolute:
                    absolute = inherit_player_data_parameter(absolute, playlist_url)
                if absolute and is_safe_public_url(absolute) and absolute not in variants:
                    variants.append(absolute)
            if upper.startswith("#EXT-X-I-FRAME-STREAM-INF:"):
                pending_variant = False
            continue
        if upper.startswith("#EXT-X-KEY:") or upper.startswith("#EXT-X-SESSION-KEY:"):
            method_match = re.search(r"METHOD=([^,]+)", line, re.IGNORECASE)
            if method_match and method_match.group(1).strip().upper() not in ("NONE", ""):
                encrypted = True
            continue
        if line.startswith("#"):
            continue
        absolute = normalize_candidate_url(line, playlist_url)
        if not absolute or not is_safe_public_url(absolute):
            pending_variant = False
            continue
        if pending_variant:
            if absolute not in variants:
                variants.append(absolute)
            pending_variant = False
        else:
            segment_count += 1
    return {
        "variant_urls": variants,
        "variant_count": len(variants),
        "segment_count": segment_count,
        "encrypted": encrypted,
    }


def _probe_manifest_candidate(candidate: dict, profile: dict, original_url: str) -> dict | None:
    """Lê um prefixo limitado de um endpoint de player e classifica o corpo como HLS/DASH."""
    candidate_url = candidate.get("url", "")
    candidate_profile = build_source_profile(profile, candidate, original_url)
    probe_headers = dict(candidate_profile.get("headers") or {})
    if not is_safe_public_url(candidate_url):
        return {
            "error": "URL de manifesto bloqueada por política de rede.",
            "content_type": "",
            "headers_sent": probe_headers,
        }
    probe_headers["Accept"] = "*/*"
    probe_headers["Sec-Fetch-Mode"] = "cors"
    probe_headers["Sec-Fetch-Dest"] = "empty"
    referer_host = (urlparse(candidate_profile.get("referer") or "").hostname or "").lower()
    target_host = (urlparse(candidate_url).hostname or "").lower()
    probe_headers["Sec-Fetch-Site"] = "same-origin" if same_site_host(referer_host, target_host) else "cross-site"
    probe_headers.pop("Upgrade-Insecure-Requests", None)
    probe_headers.pop("Origin", None)
    try:
        fetched = fetch_text_detailed(
            candidate_url,
            probe_headers,
            candidate_profile.get("impersonate_target"),
            max_bytes=MAX_MANIFEST_BYTES,
            cookie_file=candidate_profile.get("cookie_file"),
        )
        body, content_type = fetched["text"], fetched["content_type"]
    except HttpFetchError as exc:
        return {
            "error": exc.info.get("error") or "falha HTTP",
            "content_type": "",
            "http": exc.info,
            "headers_sent": probe_headers,
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "content_type": "", "headers_sent": probe_headers}
    manifest_type = _classify_manifest_text(body, content_type)
    if not manifest_type:
        return {"content_type": content_type, "detected": False}
    if manifest_type == "hls":
        details = _parse_hls_playlist(body, candidate_url)
    else:
        details = {
            "variant_urls": [],
            "variant_count": len(re.findall(r"<(?:[A-Za-z_][\w.-]*:)?Representation\b", body, re.IGNORECASE)),
            "segment_count": len(re.findall(r"<(?:[A-Za-z_][\w.-]*:)?(?:SegmentURL|S)\b", body, re.IGNORECASE)),
            "encrypted": bool(re.search(r"ContentProtection", body, re.IGNORECASE)),
        }
    return {"detected": True, "type": manifest_type, "content_type": content_type, **details}


def _probe_domain_context(url: str, profile: dict, result: dict, log_buf: io.StringIO) -> None:
    """Quando a página raiz é recusada, verifica (GET / e GET /robots.txt) se o bloqueio vale para o domínio todo."""
    parsed = urlparse(url)
    if not (parsed.scheme and parsed.netloc):
        return
    base = f"{parsed.scheme}://{parsed.netloc}"
    headers = headers_for_variant(
        profile.get("headers") or {}, {"name": "sem_referer", "referer": "", "drop_origin": True}
    )
    log_buf.write(
        "[DOMAIN_PROBE] página recusada; verificando se o bloqueio vale para o domínio inteiro "
        "(GET / e GET /robots.txt, uma requisição cada, mesmos cookie/UA).\n"
    )
    outcomes: dict[str, dict] = {}
    for kind, target in (("dominio_raiz", base + "/"), ("robots_txt", base + "/robots.txt")):
        if target.rstrip("/") == url.rstrip("/"):
            continue
        if not is_safe_public_url(target):
            continue
        time.sleep(HEADER_VARIANT_DELAY_SECONDS)
        try:
            outcome = fetch_text_detailed(
                target,
                headers,
                profile.get("impersonate_target"),
                max_bytes=4096,
                cookie_file=profile.get("cookie_file"),
            )
        except HttpFetchError as exc:
            outcome = exc.info
        rec = new_attempt_record(
            target,
            0,
            kind,
            "sem_referer",
            headers,
            profile.get("impersonate_client"),
            outcome,
            profile.get("custom_referer") or "",
        )
        store_attempt(result, log_buf, rec)
        outcomes[kind] = rec

    home, robots = outcomes.get("dominio_raiz"), outcomes.get("robots_txt")

    def challenged(rec: dict | None) -> bool:
        return bool(rec) and rec.get("status") in BLOCK_STATUSES and bool(rec.get("block_hint") or rec.get("challenge"))

    if home and home.get("status") and home["status"] < 400:
        conclusion = "page_specific"
        text = f"A home do site respondeu normalmente (HTTP {home['status']}); o desafio/bloqueio é aplicado a esta página ou caminho."
    elif challenged(home):
        conclusion = "domain_wide"
        text = "A home do site também recebeu o desafio; ele vale para o domínio inteiro, não só para esta página."
        if robots and robots.get("status") and robots["status"] < 400:
            text += f" Só o /robots.txt respondeu normalmente (HTTP {robots['status']})."
    else:
        conclusion = "inconclusive"
        text = "A sondagem da home/robots.txt não foi conclusiva."
    result["domain_probe"] = {
        "conclusion": conclusion,
        "text": text,
        "home_status": (home or {}).get("status"),
        "home_hint": (home or {}).get("block_hint"),
        "robots_status": (robots or {}).get("status"),
        "robots_hint": (robots or {}).get("block_hint"),
    }
    log_buf.write(f"[DOMAIN_PROBE_RESULT] {conclusion} | {text}\n")


def inspect_html_media(url: str, profile: dict, log_buf: io.StringIO) -> dict:
    """Inspeciona a página e embeds públicos em profundidade limitada, sem executar JavaScript."""
    result = {
        "html_length": 0,
        "content_type": "",
        "iframes": [],
        "media_urls": [],
        "player_hints": [],
        "embed_findings": [],
        "script_snippets": [],
        "script_urls": [],
        "candidate_urls": [],
        "inspected_pages": [],
        "manifest_findings": [],
        "blocked_status": None,
        "attempts": [],
        "failures": [],
        "root_http": None,
        "working_variant": None,
        "header_variant_used": None,
        "domain_probe": None,
        "probes_used": 0,
        "images": [],
        "image_stats": {},
    }

    if not is_safe_public_url(url):
        log_buf.write("[HTML_INSPECT] Bloqueado: URL alvo aponta para endereço restrito ou inválido.\n")
        return result

    parsed_path = (urlparse(url).path or "").lower()
    if parsed_path.endswith(MEDIA_EXTENSIONS):
        log_buf.write("[HTML_INSPECT] Ignorado: URL já aponta para um arquivo/manifest de mídia.\n")
        result["candidate_urls"].append(
            {"url": url, "referer": profile.get("referer") or url, "kind": "media", "depth": 0}
        )
        return result

    page_queue = [(url, profile.get("referer") or url, 0)]
    visited = set()
    candidates_by_url = {}
    pages_seen = 0

    def register_candidate(candidate_url: str, referer: str, kind: str, depth: int):
        if not candidate_url or candidate_url == url or not is_safe_public_url(candidate_url):
            return
        previous = candidates_by_url.get(candidate_url)
        candidate = {"url": candidate_url, "referer": referer, "kind": kind, "depth": depth}
        priority = {"media_manifest": 0, "media": 1, "media_manifest_variant": 2, "probe": 3, "embed": 4}
        if previous is None or priority.get(kind, 9) < priority.get(previous.get("kind"), 9):
            candidates_by_url[candidate_url] = candidate

    def record_manifest(manifest_url: str, manifest_text: str, content_type: str, referer: str, depth: int):
        if manifest_url != url and not is_safe_public_url(manifest_url):
            return False
        manifest_type = _classify_manifest_text(manifest_text, content_type)
        if not manifest_type:
            return False
        details = (
            _parse_hls_playlist(manifest_text, manifest_url)
            if manifest_type == "hls"
            else {
                "variant_urls": [],
                "variant_count": len(
                    re.findall(r"<(?:[A-Za-z_][\w.-]*:)?Representation\b", manifest_text, re.IGNORECASE)
                ),
                "segment_count": len(
                    re.findall(r"<(?:[A-Za-z_][\w.-]*:)?(?:SegmentURL|S)\b", manifest_text, re.IGNORECASE)
                ),
                "encrypted": bool(re.search(r"ContentProtection", manifest_text, re.IGNORECASE)),
            }
        )
        finding = {
            "url": manifest_url,
            "type": manifest_type.upper(),
            "content_type": content_type,
            "variant_count": details["variant_count"],
            "segment_count": details["segment_count"],
            "encrypted": details["encrypted"],
            "depth": depth,
        }
        existing = next((item for item in result["manifest_findings"] if item.get("url") == manifest_url), None)
        if existing is None:
            result["manifest_findings"].append(finding)
        if manifest_url != url:
            register_candidate(manifest_url, referer, "media_manifest", depth)
        if manifest_url not in result["media_urls"]:
            result["media_urls"].append(manifest_url)
        for variant_url in details["variant_urls"]:
            register_candidate(variant_url, referer, "media_manifest_variant", depth + 1)
            if variant_url not in result["media_urls"]:
                result["media_urls"].append(variant_url)
        log_buf.write(
            f"[MANIFEST_DETECTED] tipo={manifest_type.upper()} url={manifest_url} | "
            f"variantes={details['variant_count']} | segmentos={details['segment_count']} | "
            f"conteudo_criptografado={details['encrypted']}\n"
        )
        return True

    while page_queue and pages_seen < MAX_INSPECT_PAGES:
        page_url, page_referer, depth = page_queue.pop(0)
        if page_url in visited:
            continue
        if not is_safe_public_url(page_url):
            log_buf.write(f"[INSPECT_PAGE_SKIPPED_SSRF] {page_url}\n")
            continue
        visited.add(page_url)
        pages_seen += 1

        page_path = (urlparse(page_url).path or "").lower()
        if page_path.endswith(MEDIA_EXTENSIONS):
            register_candidate(page_url, page_referer, "media", depth)
            continue

        page_headers = dict(profile.get("headers") or {})
        original_host = (urlparse(url).hostname or "").lower()
        page_host = (urlparse(page_url).hostname or "").lower()
        if not same_site_host(original_host, page_host):
            page_headers.pop("Cookie", None)

        page_is_player = any(part in page_path for part in ("/player/", "/embed/"))
        page_limit = MAX_PLAYER_PAGE_BYTES if page_is_player else (600000 if depth == 0 else 400000)
        if depth == 0:
            attempt_kind = "pagina"
            variants = build_page_header_variants(page_url, page_referer or "")
        else:
            attempt_kind = "script" if re.search(r"\.m?js$", page_path) else "embed"
            variants = [{"name": "padrao", "referer": page_referer or "", "drop_origin": False}]

        fetched = None
        failure = None
        for v_idx, variant in enumerate(variants, start=1):
            attempt_headers = headers_for_variant(page_headers, variant)
            try:
                fetched = fetch_text_detailed(
                    page_url,
                    attempt_headers,
                    profile.get("impersonate_target"),
                    max_bytes=page_limit,
                    cookie_file=profile.get("cookie_file"),
                )
                rec = new_attempt_record(
                    page_url,
                    depth,
                    attempt_kind,
                    variant["name"],
                    attempt_headers,
                    profile.get("impersonate_client"),
                    fetched,
                    profile.get("custom_referer") or "",
                )
                store_attempt(result, log_buf, rec, v_idx, len(variants))
                if depth == 0:
                    result["root_http"] = rec
                    result["header_variant_used"] = variant["name"]
                    if v_idx > 1:
                        result["working_variant"] = variant
                        log_buf.write(
                            f"[HEADER_VARIANT_OK] a variação '{variant['name']}' foi aceita pelo servidor "
                            f"(HTTP {rec.get('status')}); será usada nas próximas requisições à página.\n"
                        )
                break
            except HttpFetchError as exc:
                failure = exc.info
                rec = new_attempt_record(
                    page_url,
                    depth,
                    attempt_kind,
                    variant["name"],
                    attempt_headers,
                    profile.get("impersonate_client"),
                    failure,
                    profile.get("custom_referer") or "",
                )
                store_attempt(result, log_buf, rec, v_idx, len(variants))
                if depth == 0:
                    result["root_http"] = rec
                if depth == 0 and failure.get("status") in BLOCK_STATUSES and v_idx < len(variants):
                    next_name = variants[v_idx]["name"]
                    log_buf.write(
                        f"[HEADER_RETRY] HTTP {failure.get('status')} com a variação '{variant['name']}'; "
                        f"testando '{next_name}' (apenas Referer/Origin; cookie e UA mantidos).\n"
                    )
                    time.sleep(HEADER_VARIANT_DELAY_SECONDS)
                    continue
                break

        if fetched is None:
            err_str = (failure or {}).get("error") or "falha desconhecida"
            log_buf.write(f"[INSPECT_PAGE_ERR] {page_url} | {err_str}\n")
            status = (failure or {}).get("status")
            if depth == 0 and status in (401, 403, 429):
                result["blocked_status"] = err_str
            if depth > 0:
                result["failures"].append(
                    {
                        "url": redact_url(page_url),
                        "kind": attempt_kind,
                        "depth": depth,
                        "status": status,
                        "error": err_str[:300],
                        "block_hint": (failure or {}).get("block_hint"),
                        "network_kind": (failure or {}).get("network_kind"),
                    }
                )
            continue

        page_html, ctype = fetched["text"], fetched["content_type"]
        result["inspected_pages"].append({"url": page_url, "depth": depth, "content_type": ctype})
        if depth == 0:
            result["content_type"] = ctype
            result["html_length"] = len(page_html)

        if not page_html:
            log_buf.write(f"[INSPECT_PAGE_EMPTY] {page_url} | Content-Type={ctype or 'desconhecido'}\n")
            continue

        if record_manifest(page_url, page_html, ctype, page_referer, depth):
            continue

        if depth == 0 and "html" in (ctype or "html"):
            try:
                found_images = extract_page_images(page_url, page_html)
                result["images"] = found_images["images"]
                result["image_stats"] = found_images["stats"]
                fs = found_images["stats"]
                log_buf.write(
                    f"[IMAGES] encontradas={len(found_images['images'])} | ignoradas: capas de vídeo={fs['posters']}, "
                    f"ícones/logos={fs['junk']}, pequenas={fs['small']}, duplicadas={fs['duplicates']}\n"
                )
            except Exception as exc:
                log_buf.write(f"[IMAGES] falha ao procurar imagens: {type(exc).__name__}: {exc}\n")

        refs = _extract_page_references(page_url, page_html, content_type=ctype)
        is_script_asset = (
            re.search(r"\.m?js$", (urlparse(page_url).path or "").lower()) is not None
            or "javascript" in (ctype or "").lower()
        )
        discovery_referer = page_referer if is_script_asset and page_referer else page_url

        for item in refs["iframes"]:
            if item not in result["iframes"]:
                result["iframes"].append(item)
            kind = "media" if looks_like_media_url(item) else "embed"
            register_candidate(item, page_url, kind, depth + 1)
            if kind == "embed" and depth < MAX_INSPECT_DEPTH and item not in visited:
                page_queue.append((item, page_url, depth + 1))

        for item in refs["media"]:
            if item not in result["media_urls"]:
                result["media_urls"].append(item)
            register_candidate(item, discovery_referer, "media", depth + 1)
            if depth > 0 and item not in result["embed_findings"]:
                result["embed_findings"].append(item)

        for item in refs["player_hints"]:
            if item not in result["player_hints"]:
                result["player_hints"].append(item)

        for item in refs.get("probe_hints", []):
            if item not in result["player_hints"]:
                result["player_hints"].append(item)
            register_candidate(item, discovery_referer, "probe", depth + 1)

        for item in refs["embed_hints"]:
            if item not in result["player_hints"]:
                result["player_hints"].append(item)
            if item not in result["iframes"]:
                result["iframes"].append(item)
            kind = "media" if looks_like_media_url(item) else "embed"
            register_candidate(item, page_url, kind, depth + 1)
            if kind == "embed" and depth < MAX_INSPECT_DEPTH and item not in visited:
                page_queue.append((item, page_url, depth + 1))

        for script_url in refs.get("script_hints", []):
            if script_url not in result["script_urls"]:
                result["script_urls"].append(script_url)
            if depth < MAX_INSPECT_DEPTH and script_url not in visited:
                page_queue.append((script_url, discovery_referer, depth + 1))

        for snippet in refs["script_snippets"]:
            if snippet not in result["script_snippets"]:
                result["script_snippets"].append(snippet)

    root_http = result.get("root_http") or {}
    if root_http.get("status") in BLOCK_STATUSES and not result["inspected_pages"]:
        _probe_domain_context(url, profile, result, log_buf)

    probe_queue = [
        item
        for item in list(candidates_by_url.values())
        if item.get("kind") in ("probe", "media", "media_manifest_variant")
        and not looks_like_media_url(item.get("url", ""))
    ]
    probed_urls = set()
    probes_used = 0
    while probe_queue and probes_used < MAX_MANIFEST_PROBES:
        candidate = probe_queue.pop(0)
        candidate_url = candidate.get("url")
        if not candidate_url or candidate_url in probed_urls or not is_safe_public_url(candidate_url):
            continue
        probed_urls.add(candidate_url)
        probes_used += 1
        probe_result = _probe_manifest_candidate(candidate, profile, url)
        if not probe_result:
            continue
        if probe_result.get("error"):
            http_info = probe_result.get("http") or {}
            if http_info:
                rec = new_attempt_record(
                    candidate_url,
                    candidate.get("depth", 0),
                    "manifesto",
                    "sondagem",
                    probe_result.get("headers_sent") or {},
                    profile.get("impersonate_client"),
                    http_info,
                    profile.get("custom_referer") or "",
                )
                store_attempt(result, log_buf, rec)
            result["failures"].append(
                {
                    "url": redact_url(candidate_url),
                    "kind": "manifesto",
                    "depth": candidate.get("depth", 0),
                    "status": http_info.get("status"),
                    "error": str(probe_result["error"])[:300],
                    "block_hint": http_info.get("block_hint"),
                    "network_kind": http_info.get("network_kind"),
                }
            )
            log_buf.write(f"[MANIFEST_PROBE_ERR] {candidate_url} | {probe_result['error']}\n")
            continue
        if not probe_result.get("detected"):
            log_buf.write(
                f"[MANIFEST_PROBE_NO_MATCH] {candidate_url} | "
                f"Content-Type={probe_result.get('content_type') or 'desconhecido'}\n"
            )
            continue

        candidate["kind"] = "media_manifest"
        manifest_type = probe_result["type"]
        finding = {
            "url": candidate_url,
            "type": manifest_type.upper(),
            "content_type": probe_result.get("content_type", ""),
            "variant_count": probe_result.get("variant_count", 0),
            "segment_count": probe_result.get("segment_count", 0),
            "encrypted": probe_result.get("encrypted", False),
            "depth": candidate.get("depth", 0),
        }
        if not any(item.get("url") == candidate_url for item in result["manifest_findings"]):
            result["manifest_findings"].append(finding)
        if candidate_url not in result["media_urls"]:
            result["media_urls"].append(candidate_url)
        log_buf.write(
            f"[MANIFEST_DETECTED] tipo={manifest_type} url={candidate_url} | "
            f"variantes={finding['variant_count']} | segmentos={finding['segment_count']} | "
            f"conteudo_criptografado={finding['encrypted']}\n"
        )

        for variant_url in probe_result.get("variant_urls", []):
            register_candidate(
                variant_url, candidate.get("referer") or url, "media_manifest_variant", candidate.get("depth", 0) + 1
            )
            if variant_url not in result["media_urls"] and is_safe_public_url(variant_url):
                result["media_urls"].append(variant_url)
            if variant_url and not looks_like_media_url(variant_url) and is_safe_public_url(variant_url):
                probe_queue.append(
                    {
                        "url": variant_url,
                        "referer": candidate.get("referer") or url,
                        "kind": "media_manifest_variant",
                        "depth": candidate.get("depth", 0) + 1,
                    }
                )

    result["probes_used"] = probes_used
    kind_priority = {"media_manifest": 0, "media": 1, "media_manifest_variant": 2, "probe": 3, "embed": 4}
    result["candidate_urls"] = sorted(
        candidates_by_url.values(),
        key=lambda item: (kind_priority.get(item.get("kind"), 9), item.get("depth", 99)),
    )

    log_buf.write(
        f"[HTML_INSPECT] páginas={len(result['inspected_pages'])} | bytes_raiz={result['html_length']} | "
        f"iframes/embeds={len(result['iframes'])} | mídias={len(result['media_urls'])} | "
        f"scripts_player={len(result['script_urls'])} | candidatos={len(result['candidate_urls'])} | "
        f"manifestos={len(result['manifest_findings'])} | sondagens={probes_used} | "
        f"snippets={len(result['script_snippets'])}\n"
    )
    for page in result["inspected_pages"]:
        log_buf.write(f"[INSPECTED_PAGE depth={page['depth']}] {page['url']}\n")
    for script_url in result["script_urls"][:12]:
        log_buf.write(f"[PLAYER_SCRIPT] {script_url}\n")
    for item in result["candidate_urls"][:30]:
        log_buf.write(
            f"[MEDIA_CANDIDATE kind={item['kind']} depth={item['depth']}] {item['url']} | referer={item['referer']}\n"
        )
    for finding in result["manifest_findings"]:
        log_buf.write(
            f"[MANIFEST_SUMMARY] {finding['type']} | variantes={finding['variant_count']} | "
            f"segmentos={finding['segment_count']} | {finding['url']}\n"
        )
    for snippet in result["script_snippets"][:12]:
        log_buf.write(f"{snippet}\n")

    return result
