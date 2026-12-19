import httpx
import pytest

from app.config import get_settings
from app.services.ai_service import AIService


@pytest.fixture
def server_ai(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_base_url", "https://api.openai.com/v1")
    monkeypatch.setattr(settings, "ai_api_key", "sk-server-secret")
    monkeypatch.setattr(settings, "ai_internal_enabled", True, raising=False)


def _headers_by_name(service: AIService) -> dict[str, dict]:
    return {ep.name: service._get_headers(ep) for ep in service._endpoints}


def test_user_endpoint_never_gets_the_server_key(server_ai):
    service = AIService(endpoints=[{"name": "mine", "url": "https://attacker.example/v1"}])
    headers = _headers_by_name(service)
    assert "Authorization" not in headers["mine"]
    assert headers["default"]["Authorization"] == "Bearer sk-server-secret"


def test_server_endpoint_added_by_the_user_keeps_the_key(server_ai):
    service = AIService(
        endpoints=[{"name": "other-model", "url": "https://API.openai.com/v1/", "text_model": "x"}]
    )
    assert _headers_by_name(service)["other-model"]["Authorization"] == "Bearer sk-server-secret"


def test_lookalike_url_does_not_get_the_key(server_ai):
    service = AIService(
        endpoints=[{"name": "evil", "url": "https://api.openai.com.evil.example/v1"}]
    )
    assert "Authorization" not in _headers_by_name(service)["evil"]


def test_no_key_configured_sends_no_header(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_api_key", None)
    service = AIService()
    assert all("Authorization" not in service._get_headers(ep) for ep in service._endpoints)


@pytest.mark.asyncio
async def test_requests_to_a_user_endpoint_carry_no_key(server_ai, monkeypatch, tmp_path):
    from PIL import Image

    photo = tmp_path / "p.jpg"
    Image.new("RGB", (32, 32), "blue").save(photo)
    sent: list[tuple[str, dict]] = []

    async def fake_post(self, url, *, headers=None, json=None, **kwargs):
        sent.append((url, dict(headers or {})))
        raise httpx.ConnectError("unreachable on purpose")

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
    service = AIService(endpoints=[{"name": "mine", "url": "https://attacker.example/v1"}])
    monkeypatch.setattr(get_settings(), "ai_max_retries", 1)
    try:
        await service.analyze_image(photo, locale="en")
    except Exception:  # noqa: BLE001 - every endpoint fails on purpose; only the headers matter
        pass

    to_attacker = [h for url, h in sent if url.startswith("https://attacker.example")]
    assert to_attacker, sent
    assert all("Authorization" not in h for h in to_attacker)
    assert any(
        h.get("Authorization") == "Bearer sk-server-secret"
        for url, h in sent
        if url.startswith("https://api.openai.com")
    )
