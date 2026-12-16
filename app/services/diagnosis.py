"""Classificação de falhas e resumo do diagnóstico exibido na interface."""

from urllib.parse import urlparse

from app.config import BLOCK_STATUSES
from app.services.http_diagnostics import block_hint_label, describe_no_response, status_phrase
from app.services.urls import redact_url


def _build_status_detail(root: dict | None, has_cookie: bool) -> str | None:
    """Texto curto com o resultado HTTP da página raiz."""
    if not root:
        return None
    status = root.get("status")
    if status:
        phrase = status_phrase(status)
        text = f"HTTP {status}{' ' + phrase if phrase else ''} na página raiz"
        if status in BLOCK_STATUSES:
            text += " (com cookie)" if has_cookie else " (sem cookie)"
        return text
    return f"Página raiz: {describe_no_response(root.get('network_kind'))}"


def apply_findings_to_summary(summary: dict, findings: dict, profile: dict) -> None:
    """Copia para o resumo os campos de diagnóstico da inspeção estática."""
    manifest_findings = findings.get("manifest_findings") or []
    root = findings.get("root_http") or {}
    summary["iframes_count"] = len(findings.get("iframes") or [])
    summary["media_urls_count"] = len(findings.get("media_urls") or [])
    summary["embed_findings_count"] = len(findings.get("embed_findings") or [])
    summary["manifest_count"] = len(manifest_findings)
    summary["hls_manifest_count"] = sum(1 for item in manifest_findings if item.get("type") == "HLS")
    summary["dash_manifest_count"] = sum(1 for item in manifest_findings if item.get("type") == "DASH")
    summary["playlist_variant_count"] = sum(int(item.get("variant_count") or 0) for item in manifest_findings)
    summary["segment_count"] = sum(int(item.get("segment_count") or 0) for item in manifest_findings)
    summary["pages_count"] = len(findings.get("inspected_pages") or [])
    summary["candidates_count"] = len(findings.get("candidate_urls") or [])
    summary["probes_count"] = int(findings.get("probes_used") or 0)
    summary["http_status"] = root.get("status")
    summary["status_detail"] = _build_status_detail(root, bool(profile.get("has_custom_cookie")))
    summary["final_url"] = root.get("final_url")
    summary["response_time_ms"] = root.get("elapsed_ms")
    summary["response_headers"] = root.get("resp_headers") or {}
    summary["response_title"] = root.get("title")
    summary["block_hint"] = root.get("block_hint")
    summary["block_hint_label"] = block_hint_label(root.get("block_hint")) or None
    summary["headers_sent"] = (
        {
            "cookie": bool(root.get("cookie")),
            "cookie_label": root.get("cookie_label"),
            "referer": root.get("referer"),
            "referer_mode": root.get("referer_mode"),
            "origin": root.get("origin"),
            "user_agent": root.get("user_agent"),
            "impersonate": root.get("impersonate"),
            "variant": root.get("label"),
        }
        if root
        else {}
    )
    summary["header_variant_used"] = findings.get("header_variant_used")
    summary["challenge"] = root.get("challenge")
    summary["domain_probe"] = findings.get("domain_probe")
    summary["cookie_info"] = profile.get("cookie_info")
    summary["has_custom_user_agent"] = bool(profile.get("has_custom_user_agent"))
    summary["attempts"] = (findings.get("attempts") or [])[:20]
    summary["secondary_failures"] = (findings.get("failures") or [])[:10]
    summary["images_count"] = len(findings.get("images") or [])
    summary["image_samples"] = [redact_url(i.get("url"), max_len=160) for i in (findings.get("images") or [])[:5]]


FAILURE_LABELS = {
    "blocked_with_cookie": "Bloqueio (401/403) na página raiz — com cookie enviado",
    "blocked_no_cookie": "Bloqueio (401/403) na página raiz — sem cookie",
    "not_found": "URL não encontrada/expirada (404/410)",
    "rate_limited": "Rate limit (429)",
    "server_error": "Erro do servidor (5xx)",
    "network": "Falha de rede/conexão",
    "blocked_secondary": "Página carregou (200); bloqueio apenas em embed/manifesto/segmento",
    "expired_media": "Página carregou (200); mídia/manifesto expirado (404/410)",
    "rate_limited_secondary": "Página carregou (200); rate limit (429) em recurso secundário",
    "no_media": "Página carregou (200), mas sem extrator e sem mídia/manifesto estático",
    "player_script": "Player em script externo sem mídia estática reconhecível",
    "no_extractable": "Fontes encontradas, mas nenhuma retornou formatos",
    "limit": "Limite do servidor",
}


NO_BYPASS_NOTE = "O programa não tenta contornar proteções (desafios anti-bot, CAPTCHA ou login)."


def limit_failure(message: str) -> dict:
    """Resultado no mesmo formato de `diagnose_failure` para quando a mídia passa de um limite do servidor."""
    return {
        "failure_kind": "limit",
        "failure_stage": "validation",
        "failure_label": FAILURE_LABELS["limit"],
        "error": message,
        "diagnostic": f"{message} Escolha outro vídeo ou baixe pelo seu próprio computador.",
    }


def apply_failure_to_summary(summary: dict, diag: dict, secondary_failures: list[dict]) -> None:
    """Copia o resultado de `diagnose_failure` (ou `limit_failure`) para o resumo exibido na interface."""
    summary["error"] = diag["error"]
    summary["diagnostic"] = diag["diagnostic"]
    summary["failure_kind"] = diag["failure_kind"]
    summary["failure_stage"] = diag["failure_stage"]
    summary["failure_label"] = diag["failure_label"]
    summary["secondary_failures"] = secondary_failures[:10]


def _is_google_block_page(url: str | None) -> bool:
    """True se a URL final é a página de bloqueio ("sorry") do Google, usada pelo YouTube."""
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    return (host == "google.com" or host.endswith(".google.com")) and parsed.path.startswith("/sorry")


def diagnose_failure(
    findings: dict,
    source_failures: list[dict],
    has_cookie: bool,
    has_custom_referer: bool,
    last_error: str | None,
    log_text: str = "",
    context: dict | None = None,
) -> dict:
    """Classifica a falha: raiz vs. recurso secundário, 401/403 (com/sem cookie), 404/410, 429, 200 sem mídia."""
    findings = findings or {}
    root = findings.get("root_http") or {}
    root_status = root.get("status")
    cookie_txt = "com cookie informado" if has_cookie else "sem cookie"
    hint = root.get("block_hint")
    hint_txt = f" Indício na resposta: {block_hint_label(hint)}." if hint else ""

    page_failures = [f for f in source_failures if f.get("kind") in ("page", "page_variant") and f.get("status")]
    secondary = [
        f
        for f in (findings.get("failures") or []) + source_failures
        if f.get("kind") not in ("page", "page_variant") and f.get("status")
    ]
    ytdlp_page_status = page_failures[0]["status"] if page_failures else None

    # Status efetivo da página: a inspeção estática tem prioridade; senão, o que o yt-dlp recebeu.
    if root_status and root_status >= 400:
        page_status, page_origin = root_status, "static"
    elif ytdlp_page_status and ytdlp_page_status >= 400:
        page_status, page_origin = ytdlp_page_status, "ytdlp"
    else:
        page_status, page_origin = root_status, "static"

    root_attempts = [a for a in findings.get("attempts") or [] if a.get("depth") == 0 and a.get("tipo") == "pagina"]
    tried_txt = "; ".join(f"{a['label']}={a.get('status') or a.get('network_kind') or 'erro'}" for a in root_attempts)

    def result(kind: str, stage: str, error: str, diagnostic: str) -> dict:
        return {
            "failure_kind": kind,
            "failure_stage": stage,
            "failure_label": FAILURE_LABELS.get(kind, kind),
            "error": error,
            "diagnostic": diagnostic,
        }

    if page_status in BLOCK_STATUSES:
        context = context or {}
        cookie_info = context.get("cookie_info") or {}
        challenge = root.get("challenge") or {}
        is_cf_challenge = hint == "cloudflare_challenge" or bool(challenge)
        parts = []
        if page_origin == "ytdlp" and root_status and root_status < 400:
            parts.append(
                f"A inspeção estática obteve HTTP {root_status}, mas a requisição do yt-dlp à página foi recusada (HTTP {page_status})."
            )
        elif len(root_attempts) > 1:
            parts.append(
                f"Foram testadas {len(root_attempts)} variações de Referer/Origin ({tried_txt}) e todas foram recusadas."
            )
        else:
            parts.append("A página recusou a requisição e não havia variação distinta de cabeçalhos para testar.")

        if is_cf_challenge:
            desc = "O Cloudflare respondeu com um desafio de verificação"
            details = []
            if challenge.get("type"):
                details.append(f"tipo '{challenge['type']}'")
            if challenge.get("turnstile"):
                details.append("com Turnstile")
            if details:
                desc += f" ({', '.join(details)})"
            desc += ". Esse desafio exige execução de JavaScript em um navegador real; o programa não o resolve."
            parts.append(desc)
        elif hint_txt:
            parts.append(hint_txt.strip())

        domain_probe = findings.get("domain_probe") or {}
        if domain_probe.get("text"):
            parts.append(domain_probe["text"])

        if not has_cookie:
            parts.append(
                "Nenhum cookie foi informado; se você tiver acesso legítimo à página no navegador, informe o Cookie da sessão"
                + (" (incluindo o cf_clearance)" if is_cf_challenge else "")
                + " ou tente outro browser em Impersonate."
            )
        elif cookie_info.get("attributes_ignored") and cookie_info.get("valid_pairs"):
            ignored = ", ".join(cookie_info["attributes_ignored"])
            parts.append(
                f"Atributos de cookie ({ignored}) foram colados junto e ignorados; cole só os pares nome=valor do cabeçalho Cookie."
                + (
                    " Nenhum cf_clearance foi enviado."
                    if is_cf_challenge and not cookie_info.get("has_cf_clearance")
                    else ""
                )
            )
        elif not cookie_info.get("valid_pairs"):
            parts.append(
                "O cookie informado não está no formato nome=valor (nenhum par válido foi reconhecido), então o servidor não recebeu "
                "um cookie utilizável. Copie o cabeçalho Cookie completo da aba Network do navegador, ou os pares em "
                "Application → Cookies (ex.: cf_clearance=...; outro=...)."
            )
        elif is_cf_challenge and not cookie_info.get("has_cf_clearance"):
            names = ", ".join(cookie_info.get("names") or [])
            parts.append(
                f"Foram enviados os cookies [{names}], mas nenhum cf_clearance, que é o cookie que comprova a validação do Cloudflare. "
                "Inclua-o (e confira se o cookie não expirou)."
            )
        elif is_cf_challenge:
            ua_txt = (
                ""
                if context.get("has_custom_user_agent")
                else " Informe no campo User-Agent o valor exato do seu navegador."
            )
            parts.append(
                "O cf_clearance foi enviado e o desafio persistiu. Esse cookie só vale para o mesmo User-Agent e o mesmo IP de saída "
                "do navegador que passou na validação, e expira."
                + ua_txt
                + " Se o app roda em Docker/WSL/VPN com IP de saída diferente do navegador, o cookie não será aceito."
            )
        else:
            parts.append(
                "O cookie foi enviado, mas o servidor manteve a recusa (sessão expirada, vinculada ao navegador/IP ou verificação anti-bot)."
            )
        if has_custom_referer:
            parts.append("O Referer informado foi testado junto com a raiz do domínio e sem Referer.")
        parts.append(NO_BYPASS_NOTE)
        return result(
            "blocked_with_cookie" if has_cookie else "blocked_no_cookie",
            "root_page",
            f"A página raiz recusou a requisição (HTTP {page_status}), {cookie_txt}.",
            " ".join(parts),
        )

    if page_status in (404, 410):
        return result(
            "not_found",
            "root_page",
            f"A URL informada não foi encontrada ou expirou (HTTP {page_status}).",
            "A página raiz respondeu que o conteúdo não existe mais nesse endereço. Confirme se o link ainda está publicado e se não foi copiado de uma sessão/URL temporária.",
        )

    if page_status == 429 and _is_google_block_page(root.get("final_url")):
        return result(
            "rate_limited",
            "root_page",
            "O Google/YouTube bloqueou o IP deste servidor (CAPTCHA, HTTP 429).",
            "Esse bloqueio é do endereço de IP do servidor, comum em hospedagem na nuvem, e não de algo que o "
            "octora possa corrigir ou contornar. Rode o octora na sua própria máquina ou rede "
            "(docker compose up) ou tente outro link.",
        )

    if page_status == 429:
        retry_after = (root.get("resp_headers") or {}).get("retry-after")
        wait_txt = f" O servidor pediu para aguardar {retry_after}." if retry_after else ""
        return result(
            "rate_limited",
            "root_page",
            "O servidor limitou as requisições (HTTP 429).",
            f"Aguarde e tente novamente em outro momento, respeitando os limites do serviço.{wait_txt}",
        )

    if page_status and page_status >= 500:
        return result(
            "server_error",
            "root_page",
            f"O servidor retornou erro interno (HTTP {page_status}).",
            "A falha parece estar no servidor de origem. Tente novamente mais tarde.",
        )

    if root and not root_status and root.get("network_kind") not in (None, "extrator"):
        kind_text = {
            "timeout": "tempo de resposta esgotado",
            "dns": "o domínio não pôde ser resolvido",
            "ssl": "falha de TLS/certificado",
            "conexao": "conexão recusada ou interrompida",
        }.get(root["network_kind"], "erro de rede")
        return result(
            "network",
            "root_page",
            f"Não foi possível obter a página raiz: {kind_text}.",
            "Nenhuma resposta HTTP foi recebida. Verifique a URL, a conectividade do container e tente novamente.",
        )

    # A partir daqui a página raiz respondeu com sucesso (ou a URL já era uma mídia).
    ok_txt = (
        f"A página carregou (HTTP {root_status})"
        if root_status
        else "A URL aponta diretamente para uma mídia/manifesto"
    )

    def sample(items: list[dict]) -> str:
        return "; ".join(f"{f['url']} (HTTP {f['status']})" for f in items[:3])

    blocked = [f for f in secondary if f.get("status") in BLOCK_STATUSES]
    if blocked:
        extra = " O cookie só é enviado a recursos do mesmo domínio." if has_cookie else ""
        hint2 = next((f.get("block_hint") for f in blocked if f.get("block_hint")), None)
        hint2_txt = f" Indício: {block_hint_label(hint2)}." if hint2 else ""
        return result(
            "blocked_secondary",
            "embed_or_manifest",
            f"{ok_txt}, mas o embed/manifesto/segmento indicado recusou a requisição (HTTP {blocked[0]['status']}).",
            f"{len(blocked)} recurso(s) secundário(s) recusaram: {sample(blocked)}.{hint2_txt}{extra} {NO_BYPASS_NOTE}",
        )

    gone = [f for f in secondary if f.get("status") in (404, 410)]
    if gone:
        return result(
            "expired_media",
            "embed_or_manifest",
            "O player apontou para um manifesto/arquivo de mídia que respondeu HTTP 404/410 (fonte removida ou endereço expirado).",
            f"A página foi inspecionada, mas a mídia indicada pelo player não está disponível nesse endereço ({sample(gone)}). Confirme se o vídeo ainda está publicado e tente novamente.",
        )

    limited = [f for f in secondary if f.get("status") == 429]
    if limited:
        return result(
            "rate_limited_secondary",
            "embed_or_manifest",
            "Um recurso do player limitou as requisições (HTTP 429).",
            f"{ok_txt}, mas {sample(limited)}. Aguarde e tente novamente em outro momento.",
        )

    pages = len(findings.get("inspected_pages") or [])
    n_iframes = len(findings.get("iframes") or [])
    n_scripts = len(findings.get("script_urls") or [])
    n_media = len(findings.get("media_urls") or [])
    n_cands = len(findings.get("candidate_urls") or [])
    n_manifests = len(findings.get("manifest_findings") or [])
    counts = f"páginas={pages}, iframes/embeds={n_iframes}, scripts de player={n_scripts}, mídias={n_media}, candidatos={n_cands}, manifestos={n_manifests}"

    if "Failed to parse JSON" in log_text and n_iframes:
        return result(
            "player_script",
            "no_media",
            last_error or "O player não forneceu uma fonte de mídia estática reconhecível.",
            "O embed contém JavaScript que não pôde ser interpretado como configuração JSON. A inspeção estática não executa o player nem contorna mecanismos de proteção.",
        )

    if n_scripts and not n_media:
        return result(
            "player_script",
            "no_media",
            last_error or "Nenhuma URL de mídia pública foi identificada nos scripts do player.",
            "Scripts externos do player foram localizados, mas não revelaram um manifesto público estático. Pode ser necessário suporte específico ao player ou uma sessão autorizada no navegador.",
        )

    if not n_cands and not n_manifests and not n_media:
        return result(
            "no_media",
            "no_media",
            f"{ok_txt}, mas nenhum extrator do yt-dlp a reconheceu e nenhuma mídia/manifesto estático foi encontrado no HTML/scripts.",
            f"Inspeção: {counts}. O player provavelmente monta a URL por JavaScript ou requisição dinâmica, e a inspeção estática não executa scripts nem contorna proteções.",
        )

    if last_error and ("Unable to extract" in last_error or "ExtractorError" in last_error):
        return result(
            "no_extractable",
            "extractor",
            last_error,
            f"A página/embed respondeu, mas o extrator não conseguiu ler a estrutura atual do player ({counts}).",
        )
    # Nenhuma regra acima reconheceu o padrão (ex.: erro genérico do yt-dlp com fontes encontradas): resposta
    # padrão para que o chamador SEMPRE receba um diagnóstico (antes a função devolvia None e o app quebrava).
    return result(
        "no_extractable",
        "extractor",
        last_error or "Nenhuma das fontes encontradas pôde ser baixada.",
        f"A página respondeu, mas nenhuma fonte pôde ser baixada ({counts}). Veja o log para o erro de cada "
        f"tentativa. {NO_BYPASS_NOTE}",
    )
