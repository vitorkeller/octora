"""Qualidades disponíveis: remoção de vídeos repetidos e seletores por altura."""

from app.services.urls import media_identity


def _entry_identity(entry: dict, index: int) -> str:
    """Chave de um vídeo extraído: URLs dos formatos (ou a URL da entrada). Sem URL, a entrada é única."""
    urls: set[str] = set()
    for fmt in entry.get("formats") or []:
        if isinstance(fmt, dict):
            raw = fmt.get("manifest_url") or fmt.get("url")
            if raw:
                urls.add(media_identity(raw))
    if not urls and entry.get("url"):
        urls.add(media_identity(entry["url"]))
    if urls:
        return "|".join(sorted(urls))
    return f"__entry_{index}"


def dedupe_playlist_entries(entries: list) -> tuple[list, int]:
    """Remove entradas repetidas (a mesma mídia listada duas vezes na página). Mantém a ordem original."""
    unique: list = []
    seen: set[str] = set()
    duplicates = 0
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            unique.append(entry)
            continue
        key = _entry_identity(entry, idx)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(entry)
    return unique, duplicates


def analyze_videos(info: dict | None) -> dict:
    """Resume quantas ocorrências e quantos vídeos únicos existem em um info_dict do yt-dlp."""
    empty = {"total_entries": 0, "unique_entries": [], "duplicates": 0, "unique_count": 0, "multi": False}
    if not isinstance(info, dict):
        return empty
    entries = info.get("entries")
    if isinstance(entries, list):
        valid = [e for e in entries if isinstance(e, dict)]
        unique, duplicates = dedupe_playlist_entries(valid)
        return {
            "total_entries": len(valid),
            "unique_entries": unique,
            "duplicates": duplicates,
            "unique_count": len(unique),
            "multi": len(unique) > 1,
        }
    if info.get("formats") or info.get("url"):
        return {**empty, "unique_count": 1}
    return empty


def build_height_format_selector(height: int, with_audio: bool = True) -> str:
    """Seletor 'até esta altura'. Se um vídeo não tiver a altura, usa a mais próxima abaixo (ou a menor acima).

    Com ``with_audio=False`` prefere faixas só de vídeo; se o site só oferece arquivos com áudio embutido,
    o áudio é removido depois pelo servidor (ffmpeg), então o resultado final sempre fica mudo.
    """
    h = int(height)
    if not with_audio:
        return (
            f"bestvideo[height<={h}][ext=mp4]/bestvideo[height<={h}]/"
            f"best[height<={h}][ext=mp4]/best[height<={h}]/best[height<=?{h}]/worst"
        )
    return (
        f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/best[height<={h}][ext=mp4]/"
        f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best[height<=?{h}]/worst"
    )


def _legacy_quality_options(targets: list[tuple[str, dict]]) -> list[dict]:
    options: list[dict] = []
    seen_ids = set()

    for prefix, item in targets:
        fmts = item.get("formats") or []
        # Há alguma faixa só de áudio (ou com áudio) para mesclar com os formatos só de vídeo?
        has_audio_source = any(
            isinstance(f, dict) and (f.get("acodec") or "none") != "none" and f.get("format_id") for f in fmts
        )
        for f in fmts:
            if not isinstance(f, dict):
                continue
            fmt_id = f.get("format_id")
            if not fmt_id:
                continue
            ext = f.get("ext") or "?"
            height = f.get("height")
            width = f.get("width")
            vcodec = f.get("vcodec") or "none"
            acodec = f.get("acodec") or "none"
            fps = f.get("fps")
            note = f.get("format_note") or ""

            if height and width:
                res_label = f"{width}x{height} ({height}p)"
            elif height:
                res_label = f"{height}p"
            elif vcodec == "none" and acodec != "none":
                res_label = f"Somente áudio ({acodec})"
            else:
                res_label = note or str(fmt_id)

            fps_label = f" {int(fps)}fps" if fps else ""
            # Formatos só de vídeo (comuns no YouTube) não têm áudio próprio: o download junta o melhor
            # áudio disponível (valor "id+bestaudio"). Só é "sem áudio" se o site não oferece nenhum áudio.
            video_only = vcodec != "none" and acodec == "none"
            if video_only:
                audio_label = "áudio incluído" if has_audio_source else "sem áudio"
            else:
                audio_label = ""
            extra_parts = [p for p in [ext, f"{fps_label.strip()}" if fps_label else "", audio_label] if p]
            label = f"{prefix}{res_label} [{', '.join(extra_parts)}] (id: {fmt_id})".strip()

            value = str(fmt_id)
            if vcodec != "none" and acodec == "none":
                value = f"{fmt_id}+bestaudio[ext=m4a]/{fmt_id}+bestaudio/{fmt_id}"

            dedup_key = f"{value}|{label}"
            if dedup_key not in seen_ids:
                seen_ids.add(dedup_key)
                options.append(
                    {
                        "label": label,
                        "value": value,
                        "height": height or 0,
                    }
                )

    options.sort(key=lambda x: x.get("height", 0), reverse=True)
    return options


def _multi_video_quality_options(unique_entries: list[dict]) -> list[dict]:
    """Qualidades por altura para páginas com vários vídeos: a escolhida vale para todos os vídeos."""
    total = len(unique_entries)
    counts: dict[int, int] = {}
    for entry in unique_entries:
        heights: set[int] = set()
        for fmt in entry.get("formats") or []:
            if not isinstance(fmt, dict) or not fmt.get("format_id") or fmt.get("vcodec") == "none":
                continue
            h = fmt.get("height")
            if isinstance(h, (int, float)) and h > 0:
                heights.add(int(h))
        for h in heights:
            counts[h] = counts.get(h, 0) + 1

    options: list[dict] = []
    for h in sorted(counts, reverse=True):
        n = counts[h]
        scope = f"todos os {total} vídeos" if n == total else f"{n} de {total} vídeos; nos demais, a mais próxima"
        options.append(
            {
                "label": f"{h}p — {scope}",
                "value": build_height_format_selector(h),
                "height": h,
                "multi": True,
                "videos": total,
                "matches": n,
            }
        )
    return options


def extract_quality_options(info: dict) -> list[dict]:
    """Extrai exclusivamente as qualidades/formatos encontrados no site via yt-dlp.

    Com vários vídeos distintos, as opções são por altura (ex.: 720p) e valem para todos eles.
    Entradas repetidas (a mesma mídia listada duas vezes) são ignoradas.
    """
    if not isinstance(info, dict):
        return []

    entries = info.get("entries")
    if isinstance(entries, list):
        analysis = analyze_videos(info)
        unique = analysis["unique_entries"]
        if analysis["multi"]:
            multi_options = _multi_video_quality_options([e for e in unique if isinstance(e, dict)])
            if multi_options:
                return multi_options
            targets = [
                (f"Vídeo {idx} - ", entry) for idx, entry in enumerate(unique, start=1) if isinstance(entry, dict)
            ]
        elif unique and isinstance(unique[0], dict):
            targets = [("", unique[0])]
        else:
            targets = []
    else:
        targets = [("", info)]

    return _legacy_quality_options(targets)


# Qualidades padronizadas exibidas na interface (rótulo, altura máxima em pixels).
STANDARD_TIERS: tuple[tuple[str, int], ...] = (
    ("8K", 4320),
    ("4K", 2160),
    ("1440p", 1440),
    ("1080p", 1080),
    ("720p", 720),
    ("480p", 480),
    ("360p", 360),
    ("240p", 240),
    ("144p", 144),
)


def _video_heights(info: dict) -> list[int]:
    """Alturas (px) de todos os formatos com vídeo encontrados em info (vídeo único ou lista de vídeos)."""
    sources: list[dict] = []
    entries = info.get("entries")
    if isinstance(entries, list):
        sources.extend(e for e in entries if isinstance(e, dict))
    sources.append(info)
    heights: list[int] = []
    for src in sources:
        for fmt in src.get("formats") or []:
            if not isinstance(fmt, dict) or fmt.get("vcodec") == "none":
                continue
            h = fmt.get("height")
            if isinstance(h, (int, float)) and h > 0:
                heights.append(int(h))
    return heights


def build_quality_tiers(info: dict | None) -> dict:
    """Lista padronizada (8K…144p) com a disponibilidade de cada nível para a mídia analisada.

    Um nível fica disponível se a mídia tem vídeo nessa altura ou acima dela (o seletor "até esta altura" usa
    então o formato mais próximo abaixo). `exact` indica que existe um formato dentro da faixa do nível.
    O padrão é o menor nível que alcança a maior altura encontrada, ou seja, a melhor qualidade disponível.
    """
    heights = _video_heights(info) if isinstance(info, dict) else []
    max_height = max(heights) if heights else None
    ceiling = None
    if max_height is not None:
        reachable = [h for _label, h in STANDARD_TIERS if h >= max_height]
        ceiling = min(reachable) if reachable else STANDARD_TIERS[0][1]

    tiers: list[dict] = []
    for index, (label, tier_height) in enumerate(STANDARD_TIERS):
        lower = STANDARD_TIERS[index + 1][1] if index + 1 < len(STANDARD_TIERS) else 0
        tiers.append(
            {
                "label": label,
                "height": tier_height,
                "available": ceiling is None or tier_height <= ceiling,
                "exact": any(lower < h <= tier_height for h in heights),
                "selector": build_height_format_selector(tier_height),
                "selector_mute": build_height_format_selector(tier_height, with_audio=False),
            }
        )
    default_height = ceiling if ceiling is not None else STANDARD_TIERS[0][1]
    default_label = next(label for label, h in STANDARD_TIERS if h == default_height)
    return {"tiers": tiers, "default": default_label, "max_height": max_height}


def extract_subtitle_options(info: dict | None) -> list[dict]:
    """Idiomas de legenda disponíveis: legendas manuais e as automáticas no idioma original ("-orig")."""
    if not isinstance(info, dict):
        return []
    sources: list[dict] = []
    entries = info.get("entries")
    if isinstance(entries, list):
        sources.extend(e for e in entries if isinstance(e, dict))
    else:
        sources.append(info)

    found: dict[str, dict] = {}
    for src in sources:
        for lang, tracks in (src.get("subtitles") or {}).items():
            if lang and tracks and lang != "live_chat":
                found[lang] = {"lang": lang, "auto": False}
        for lang, tracks in (src.get("automatic_captions") or {}).items():
            if lang and tracks and lang.endswith("-orig") and lang not in found:
                found[lang] = {"lang": lang, "auto": True}
    return sorted(found.values(), key=lambda item: (item["auto"], item["lang"]))
