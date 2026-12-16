"""O diagnóstico final precisa SEMPRE devolver uma explicação (antes podia devolver None e quebrar o download)."""

import pytest

from app.services.diagnosis import apply_failure_to_summary, diagnose_failure, limit_failure
from app.services.http_diagnostics import _classify_network_error, describe_no_response

PAGE_OK = {
    "root_http": {"status": 200},
    "candidate_urls": [],
    "iframes": [],
    "script_urls": [],
    "media_urls": [],
    "inspected_pages": ["https://site.example/"],
}


def diagnose(findings=None, failures=None, last_error="erro", log=""):
    return diagnose_failure({**PAGE_OK, **(findings or {})}, failures or [], False, False, last_error, log, None)


def test_page_without_any_media_is_reported_as_no_media():
    assert diagnose()["failure_kind"] == "no_media"


@pytest.mark.parametrize(
    ("root_http", "expected"),
    [
        ({"status": 403}, "blocked_no_cookie"),
        ({"status": 404}, "not_found"),
        ({"status": 429}, "rate_limited"),
        ({"status": None, "network_kind": "dns"}, "network"),
    ],
)
def test_root_page_problems_are_classified(root_http, expected):
    assert diagnose({"root_http": root_http})["failure_kind"] == expected


def test_google_sorry_page_is_explained_as_server_ip_block():
    """O 429 que termina em google.com/sorry é bloqueio do IP do servidor; a mensagem não sugere contorno."""
    sorry = "https://www.google.com/sorry/index?continue=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3Dx"
    diagnosis = diagnose({"root_http": {"status": 429, "final_url": sorry}})
    assert diagnosis["failure_kind"] == "rate_limited"
    assert "IP" in diagnosis["error"]
    assert "contornar" in diagnosis["diagnostic"]


def test_plain_429_keeps_the_generic_message():
    diagnosis = diagnose({"root_http": {"status": 429, "final_url": "https://site.example/"}})
    assert "IP" not in diagnosis["error"]


def test_unrecognised_failure_still_gets_a_diagnosis_instead_of_none():
    """Regressão: com candidatos encontrados e um erro genérico nenhuma regra casava e a função devolvia None."""
    findings = {"candidate_urls": [{"url": "https://x/y.mp4"}], "media_urls": ["https://x/y.mp4"]}
    failures = [{"url": "https://x/y.mp4", "kind": "media", "status": None, "network_kind": None, "error": "boom"}]
    result = diagnose(findings, failures, last_error="DownloadError: boom")
    assert result is not None
    assert result["failure_kind"] == "no_extractable"
    assert "boom" in result["error"] and result["diagnostic"]


def test_extractor_errors_are_not_called_network_errors():
    """Regressão: 'Unable to extract' (player do Blogger) aparecia como 'sem resposta HTTP (rede)'."""
    assert _classify_network_error("ExtractorError: Unable to extract VIDEO_CONFIG") == "extrator"
    assert _classify_network_error("ERROR: Unsupported URL: https://x") == "extrator"
    assert "extrator" in describe_no_response("extrator") and "rede" in describe_no_response("extrator")
    assert _classify_network_error("timed out") == "timeout"
    assert _classify_network_error("Name or service not known") == "dns"
    assert _classify_network_error("algo estranho") == "rede"


def test_extractor_failure_on_root_page_does_not_become_a_network_diagnosis():
    result = diagnose({"root_http": {"status": None, "network_kind": "extrator"}})
    assert result["failure_kind"] != "network"


def test_limit_failure_has_the_same_shape_as_a_diagnosis():
    result = limit_failure("O vídeo dura 99999 s e o limite deste servidor é 14400 s.")
    assert set(result) == set(diagnose())
    assert result["failure_kind"] == "limit" and "99999" in result["error"]


def test_apply_failure_to_summary_copies_fields_and_caps_secondary_failures():
    summary: dict = {}
    apply_failure_to_summary(summary, diagnose(), [{"n": i} for i in range(30)])
    assert summary["failure_kind"] == "no_media" and summary["error"] and summary["diagnostic"]
    assert len(summary["secondary_failures"]) == 10
