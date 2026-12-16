"""Suporte à personificação de navegador (curl_cffi) usada nas requisições do yt-dlp."""


def _detect_impersonate_support() -> tuple[bool, object]:
    """Detecta com segurança se ImpersonateTarget e curl_cffi estão disponíveis."""
    try:
        import curl_cffi  # noqa: F401
    except Exception:
        return False, None

    for mod_path in (
        "yt_dlp.networking.impersonate",
        "yt_dlp.utils._impersonate",
    ):
        try:
            mod = __import__(mod_path, fromlist=["ImpersonateTarget"])
            cls = getattr(mod, "ImpersonateTarget", None)
            if cls is not None:
                return True, cls
        except Exception:
            continue

    return False, None


HAS_IMPERSONATE, IMPERSONATE_TARGET_CLS = _detect_impersonate_support()

# Runtimes JavaScript que o yt-dlp pode usar (YouTube). Por padrão ele só procura o Deno; o Node 22+
# é o que a imagem Docker traz. O yt-dlp ignora o que não estiver instalado.
JS_RUNTIMES: dict[str, dict] = {"deno": {}, "node": {}}


def build_impersonate_target(client: str = "chrome"):
    """Cria o alvo de impersonation do yt-dlp caso curl_cffi esteja disponível."""
    if not HAS_IMPERSONATE or IMPERSONATE_TARGET_CLS is None:
        return None
    parts = (client or "chrome").split(":", 1)
    browser = parts[0].strip() or "chrome"
    os_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
    try:
        return IMPERSONATE_TARGET_CLS(client=browser, os=os_name)
    except TypeError:
        try:
            return IMPERSONATE_TARGET_CLS(browser)
        except Exception:
            return None


def default_user_agent_for_client(client: str | None) -> str:
    c = (client or "chrome").lower()
    if "safari" in c:
        return (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        )
    if "firefox" in c:
        return "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:136.0) Gecko/20100101 Firefox/136.0"
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
