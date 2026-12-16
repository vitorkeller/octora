"""Proteção contra SSRF: o servidor nunca deve abrir conexões para a rede interna a pedido do usuário."""

import socket

import pytest

from app.services.urls import is_forbidden_ip, is_safe_public_url, validate_public_url


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.0.10",
        "169.254.169.254",  # metadados de nuvem (AWS/GCP/Oracle)
        "100.64.0.1",  # CGNAT: não é "private" no Python, mas também não é público
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fd00::1",
        "::ffff:127.0.0.1",  # IPv4 interno embrulhado em IPv6
    ],
)
def test_internal_and_reserved_addresses_are_forbidden(address):
    assert is_forbidden_ip(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "93.184.216.34", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert not is_forbidden_ip(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8099/x",
        "http://localhost/x",
        "http://app.localhost/x",
        "http://[::1]/x",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "ftp://example.com/x",
        "javascript:alert(1)",
        "http://user:pass@93.184.216.34/x",
        "http:///sem-host",
        "",
    ],
)
def test_dangerous_urls_are_rejected(url):
    with pytest.raises(ValueError):
        validate_public_url(url)
    assert not is_safe_public_url(url)


def test_public_ip_literal_is_accepted():
    assert validate_public_url("https://93.184.216.34/video.mp4") == "https://93.184.216.34/video.mp4"


def _fake_dns(monkeypatch, *addresses):
    def fake_getaddrinfo(host, port, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


def test_hostname_resolving_to_a_private_address_is_rejected(monkeypatch):
    _fake_dns(monkeypatch, "10.0.0.5")
    with pytest.raises(ValueError, match="restrito"):
        validate_public_url("http://parece-publico.example/x")


def test_hostname_with_any_private_record_is_rejected(monkeypatch):
    _fake_dns(monkeypatch, "93.184.216.34", "127.0.0.1")  # um registro público não "salva" o privado
    assert not is_safe_public_url("http://misto.example/x")


def test_hostname_resolving_only_to_public_addresses_is_accepted(monkeypatch):
    _fake_dns(monkeypatch, "93.184.216.34")
    assert validate_public_url("https://video.example/a.mp4") == "https://video.example/a.mp4"


def test_unresolvable_host_gives_a_clear_error(monkeypatch):
    def boom(*_a, **_k):
        raise socket.gaierror("nope")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    with pytest.raises(ValueError, match="resolver"):
        validate_public_url("http://nao-existe.example/")
