"""Settings parsing and defaults."""

from __future__ import annotations

from nexova_mcp.config import (
    DEFAULT_SCOPES,
    Settings,
    _as_float,
    _as_non_negative_float,
    _split_scopes,
)


def test_defaults_are_local_development_safe():
    settings = Settings()
    assert settings.resource_url == "http://localhost:8100/mcp"
    assert settings.issuer == "http://localhost:8090/realms/nexova"
    assert settings.scopes_supported == DEFAULT_SCOPES
    assert settings.effective_audience == "nexova-mcp"


def test_from_env_defaults_to_stable_audience(monkeypatch):
    monkeypatch.setattr("nexova_mcp.config.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("MCP_AUTH_AUDIENCE", raising=False)

    settings = Settings.from_env()

    assert settings.effective_audience == "nexova-mcp"


def test_effective_audience_prefers_explicit_audience():
    settings = Settings(resource_url="http://resource.test/mcp", audience="api://x")
    assert settings.effective_audience == "api://x"


def test_scope_parsing_and_fallback():
    assert _split_scopes("a, b ,c") == ("a", "b", "c")
    assert _split_scopes("") == DEFAULT_SCOPES
    assert _split_scopes(None) == DEFAULT_SCOPES


def test_timeout_parsing_rejects_non_positive():
    assert _as_float("2.5", 5.0) == 2.5
    assert _as_float("0", 5.0) == 5.0
    assert _as_float("-1", 5.0) == 5.0
    assert _as_float("nope", 5.0) == 5.0


def test_discovery_delay_allows_zero():
    assert _as_non_negative_float("0", 2.0) == 0.0
    assert _as_non_negative_float("1.5", 2.0) == 1.5
    assert _as_non_negative_float("-1", 2.0) == 2.0


def test_from_env_reads_overrides(monkeypatch):
    # Do not load the repository .env during the test.
    monkeypatch.setattr("nexova_mcp.config.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("MCP_RESOURCE_URL", "http://public.test/mcp")
    monkeypatch.setenv("MCP_AUTH_ISSUER", "https://auth.test/realms/nexova")
    monkeypatch.setenv("MCP_AUTH_AUDIENCE", "http://public.test/mcp")
    monkeypatch.setenv("MCP_SCOPES_SUPPORTED", "inventory:read")
    monkeypatch.setenv("MCP_INVENTORY_API_URL", "http://inv.test")
    monkeypatch.setenv("MCP_INCIDENTS_API_URL", "http://inc.test")
    monkeypatch.setenv("MCP_SERVICE_LOGIN_URL", "http://auth.test/auth/login")
    monkeypatch.setenv("MCP_SERVICE_EMAIL", "svc@test.local")
    monkeypatch.setenv("MCP_SERVICE_PASSWORD", "pw")
    monkeypatch.setenv("MCP_TOOL_TIMEOUT_SECONDS", "3")

    settings = Settings.from_env()

    assert settings.resource_url == "http://public.test/mcp"
    assert settings.issuer == "https://auth.test/realms/nexova"
    assert settings.effective_audience == "http://public.test/mcp"
    assert settings.scopes_supported == ("inventory:read",)
    assert settings.inventory_api_url == "http://inv.test"
    assert settings.incidents_api_url == "http://inc.test"
    assert settings.service_login_url == "http://auth.test/auth/login"
    assert settings.service_email == "svc@test.local"
    assert settings.tool_timeout_seconds == 3.0
