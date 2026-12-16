"""Imagens da página: detecção das imagens de conteúdo e download (opção separada)."""

import contextlib
import html as html_lib
import os
import re
from urllib.parse import unquote, urljoin, urlparse

import yt_dlp

from app.config import IMAGE_EXTENSIONS, IMAGE_JUNK_RE, MAX_IMAGE_BYTES, MAX_IMAGES, MIN_IMAGE_SIDE_PX
from app.services.http_diagnostics import HttpFetchError, fetch_text_detailed
from app.services.profiles import build_source_profile
from app.services.storage import register_ready_file, remove_file
from app.services.urls import is_safe_public_url, media_identity, redact_url

_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)


_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")


_POSTER_RE = re.compile(r"""\b(?:data-)?poster\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


_ANCHOR_IMG_RE = re.compile(
    r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["'][^>]*>\s*(<img\b[^>]*>)""", re.IGNORECASE | re.DOTALL
)


def _parse_tag_attrs(tag: str) -> dict:
    return {
        m.group(1).lower(): html_lib.unescape(m.group(2) or m.group(3) or m.group(4) or "")
        for m in _ATTR_RE.finditer(tag)
    }


def _best_srcset_url(value: str) -> str | None:
    best, best_weight = None, -1.0
    for part in (value or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        weight = 0.0
        if len(bits) > 1:
            m = re.match(r"(\d+(?:\.\d+)?)[wx]", bits[1])
            weight = float(m.group(1)) if m else 0.0
        if weight >= best_weight:
            best, best_weight = bits[0], weight
    return best


def _declared_side(attrs: dict, name: str) -> int | None:
    """Largura/altura declarada na tag <img> (ex.: width="640" ou "640px"); None se ausente."""
    match = re.match(r"\d+", (attrs.get(name) or "").strip())
    return int(match.group(0)) if match else None


def _image_url_ext(url: str) -> str:
    return os.path.splitext(unquote(urlparse(url).path or ""))[1].lower()


def extract_page_images(page_url: str, page_html: str) -> dict:
    """Encontra as imagens de conteúdo da página (sem executar JavaScript).

    Ignora capas (poster) de vídeos, ícones/logos, imagens pequenas e duplicadas
    (a mesma imagem repetida, ex.: versões frente/verso ou lazy-load).
    """
    stats = {"posters": 0, "junk": 0, "small": 0, "duplicates": 0, "other": 0}
    if not page_html:
        return {"images": [], "stats": stats}

    posters = set()
    for m in _POSTER_RE.finditer(page_html):
        posters.add(media_identity(urljoin(page_url, html_lib.unescape(m.group(1).strip()))))

    full_by_tag: dict[str, str] = {}
    for m in _ANCHOR_IMG_RE.finditer(page_html):
        href = html_lib.unescape(m.group(1).strip())
        if _image_url_ext(urljoin(page_url, href)) in IMAGE_EXTENSIONS:
            full_by_tag[m.group(2)] = href

    images: list[dict] = []
    seen: set[str] = set()

    for m in _IMG_TAG_RE.finditer(page_html):
        tag = m.group(0)
        attrs = _parse_tag_attrs(tag)
        raw = (
            full_by_tag.get(tag)
            or attrs.get("data-src")
            or attrs.get("data-original")
            or attrs.get("data-lazy-src")
            or attrs.get("data-full")
            or _best_srcset_url(attrs.get("srcset") or attrs.get("data-srcset") or "")
            or attrs.get("src")
            or ""
        ).strip()
        if not raw or raw.startswith("data:"):
            continue
        full = urljoin(page_url, raw)
        if urlparse(full).scheme not in ("http", "https"):
            continue
        if _image_url_ext(full) not in IMAGE_EXTENSIONS:
            stats["other"] += 1
            continue
        if IMAGE_JUNK_RE.search(f"{unquote(urlparse(full).path)} {attrs.get('class', '')}"):
            stats["junk"] += 1
            continue

        width, height = _declared_side(attrs, "width"), _declared_side(attrs, "height")
        known = [v for v in (width, height) if v]
        if known and max(known) < MIN_IMAGE_SIDE_PX:
            stats["small"] += 1
            continue

        identity = media_identity(full)
        if identity in posters:
            stats["posters"] += 1
            continue
        if identity in seen:
            stats["duplicates"] += 1
            continue
        seen.add(identity)
        images.append({"url": full, "width": width, "height": height})
        if len(images) >= MAX_IMAGES:
            break

    return {"images": images, "stats": stats}


def _sniff_image_ext(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return ".avif"
    if head[:2] == b"BM":
        return ".bmp"
    return None


def download_page_images(url: str, profile: dict, safe_title: str, tmp_prefix: str, log) -> dict:
    """Baixa as imagens de conteúdo da página (opcional). `log` recebe cada linha de log.

    Retorna {"found": n, "files": [...], "failed": [...], "error": str | None}.
    """
    from yt_dlp.networking import Request

    out = {"found": 0, "files": [], "failed": [], "error": None, "stats": {}}
    page_source = {"url": url, "referer": profile.get("referer") or url, "kind": "page", "depth": 0}
    page_headers = build_source_profile(profile, page_source, url)["headers"]

    try:
        fetched = fetch_text_detailed(
            url,
            page_headers,
            profile.get("impersonate_target"),
            max_bytes=1500000,
            cookie_file=profile.get("cookie_file"),
        )
    except HttpFetchError as exc:
        out["error"] = f"não foi possível ler a página para procurar imagens: {exc}"
        log(f"[IMAGES] {out['error']}")
        return out

    page_url = fetched.get("final_url") or url
    found = extract_page_images(page_url, fetched.get("text") or "")
    images = found["images"]
    out["found"] = len(images)
    out["stats"] = found["stats"]
    st = found["stats"]
    log(
        f"[IMAGES] encontradas={len(images)} | ignoradas: capas de vídeo={st['posters']}, "
        f"ícones/logos={st['junk']}, pequenas={st['small']}, duplicadas={st['duplicates']}"
    )
    if not images:
        return out

    img_headers = {
        k: v
        for k, v in (profile.get("headers") or {}).items()
        if k.lower() not in ("cookie", "origin", "upgrade-insecure-requests", "sec-fetch-mode", "referer", "accept")
    }
    img_headers["Accept"] = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
    opts = {"quiet": True, "no_warnings": True, "socket_timeout": 20, "http_headers": img_headers}
    if profile.get("impersonate_target") is not None:
        opts["impersonate"] = profile["impersonate_target"]
    if profile.get("cookie_file"):
        opts["cookiefile"] = profile["cookie_file"]

    pad = max(2, len(str(len(images))))
    with yt_dlp.YoutubeDL(opts) as ydl:
        for n, img in enumerate(images, start=1):
            img_url = img["url"]
            label = redact_url(img_url, max_len=160)
            tmp_path = f"{tmp_prefix}_{n:04d}.tmp"
            try:
                # A lista de imagens vem do HTML da página (não confiável): sem esta checagem uma página poderia
                # apontar <img> para http://127.0.0.1/... ou para a rede interna do servidor (SSRF).
                if not is_safe_public_url(img_url):
                    raise ValueError("o endereço da imagem não é público (bloqueado por segurança)")
                req = Request(
                    img_url, headers={"Referer": page_url, "Sec-Fetch-Dest": "image", "Sec-Fetch-Mode": "no-cors"}
                )
                resp = ydl.urlopen(req)
                ctype = ""
                with contextlib.suppress(Exception):  # sem cabeçalhos: só perdemos o texto do erro
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                total = 0
                ext = None
                with open(tmp_path, "wb") as handle:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        if ext is None:
                            ext = _sniff_image_ext(chunk[:16])
                            if ext is None:
                                raise ValueError(
                                    f"o conteúdo não é uma imagem (Content-Type={ctype or 'desconhecido'})"
                                )
                        total += len(chunk)
                        if total > MAX_IMAGE_BYTES:
                            raise ValueError("imagem maior que o limite permitido")
                        handle.write(chunk)
                if ext is None or total == 0:
                    raise ValueError("resposta vazia")
                final_tmp = f"{tmp_prefix}_{n:04d}{ext}"
                os.replace(tmp_path, final_tmp)
                name = f"{safe_title} - imagem {n:0{pad}d}{ext}"
                token, ready_path = register_ready_file(final_tmp, name)
                out["files"].append(
                    {
                        "kind": "image",
                        "filename": name,
                        "download_url": f"/file/{token}",
                        "size_bytes": total,
                        "source": label,
                        "path": ready_path,
                    }
                )
                log(f"[IMAGE {n}/{len(images)}] OK ({total} bytes) {label}")
            except Exception as exc:
                reason = f"{type(exc).__name__}: {str(exc)[:200]}"
                out["failed"].append({"kind": "image", "source": label, "error": reason})
                log(f"[IMAGE {n}/{len(images)}] FALHOU {label} | {reason}")
            finally:
                remove_file(tmp_path)
    return out
