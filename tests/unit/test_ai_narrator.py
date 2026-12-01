"""GigaChat narration: OAuth caching, bounded output and safe fallback."""

from __future__ import annotations

import json
from typing import Any

from app.adapters.ai import (
    DeterministicNarrator,
    GigaChatNarrator,
    set_narrator,
)
from app.core.config import Settings


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self.payload = payload
        self.status = status

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    def json(self) -> dict[str, Any]:
        return self.payload


class FakeHTTP:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.oauth_calls = 0
        self.chat_calls = 0
        self.fail_chat = False

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"url": url, **kwargs})
        if url.endswith("/oauth"):
            self.oauth_calls += 1
            return FakeResponse({"access_token": "test-access-token", "expires_at": 9_999_999_999_999})
        self.chat_calls += 1
        if self.fail_chat:
            return FakeResponse({}, status=500)
        return FakeResponse({"choices": [{"message": {"content": "  Краткий пересказ фактов.  "}}]})


def _settings() -> Settings:
    return Settings(
        app_env="testing",
        gigachat_auth_key="dGVzdC1hdXRoLWtleQ==",
        gigachat_base_url="https://giga.example/v1",
        gigachat_oauth_url="https://giga.example/oauth",
        gigachat_model="GigaChat",
        ai_timeout_seconds=5,
    )


def _facts() -> dict[str, Any]:
    return {
        "agent_title": "Бизнес-аналитик",
        "question": "Как доставка?",
        "facts": ["Принято 10 заявок.", "Доставлено 8 (80.0%)."],
        "hypotheses": ["Возможна задержка сверки."],
        "unknowns": ["Нет свежих данных проверки."],
    }


def test_deterministic_narrator_returns_none() -> None:
    assert DeterministicNarrator().narrate(**_facts()) is None


def test_gigachat_caches_token_and_returns_text() -> None:
    http = FakeHTTP()
    narrator = GigaChatNarrator(settings=_settings(), http_client=http)
    first = narrator.narrate(**_facts())
    second = narrator.narrate(**_facts())
    assert first == "Краткий пересказ фактов."
    assert second == first
    assert http.oauth_calls == 1
    assert http.chat_calls == 2

    oauth = http.requests[0]
    assert oauth["headers"]["Authorization"].startswith("Basic ")
    assert oauth["data"] == {"scope": "GIGACHAT_API_PERS"}
    assert oauth["headers"]["RqUID"]

    chat = http.requests[1]
    assert chat["url"] == "https://giga.example/v1/chat/completions"
    assert chat["headers"]["Authorization"] == "Bearer test-access-token"
    assert chat["json"]["model"] == "GigaChat"
    system_prompt = chat["json"]["messages"][0]["content"]
    assert "недоверенный" in system_prompt
    user_prompt = chat["json"]["messages"][1]["content"]
    assert "Принято 10 заявок." in user_prompt
    assert "dGVzdC1hdXRoLWtleQ==" not in user_prompt


def test_gigachat_output_is_clipped() -> None:
    class LongHTTP(FakeHTTP):
        def post(self, url: str, **kwargs: Any) -> FakeResponse:
            if url.endswith("/oauth"):
                return super().post(url, **kwargs)
            return FakeResponse({"choices": [{"message": {"content": "я" * 5000}}]})

    narrator = GigaChatNarrator(settings=_settings(), http_client=LongHTTP())
    text = narrator.narrate(**_facts())
    assert text is not None
    assert len(text) <= 1200


def test_gigachat_failure_falls_back_to_none() -> None:
    http = FakeHTTP()
    http.fail_chat = True
    narrator = GigaChatNarrator(settings=_settings(), http_client=http)
    assert narrator.narrate(**_facts()) is None


def test_invalid_json_response_falls_back() -> None:
    class BadHTTP(FakeHTTP):
        def post(self, url: str, **kwargs: Any) -> FakeResponse:
            if url.endswith("/oauth"):
                return super().post(url, **kwargs)
            return FakeResponse({"choices": []})

    narrator = GigaChatNarrator(settings=_settings(), http_client=BadHTTP())
    assert narrator.narrate(**_facts()) is None


def test_set_narrator_hook_restores_deterministic() -> None:
    set_narrator(None)
    assert DeterministicNarrator().name == "deterministic"
    # Serialising the prompt must not expose the authorization key.
    prompt = GigaChatNarrator(settings=_settings(), http_client=FakeHTTP())._prompt(**_facts())
    assert "dGVzdC1hdXRoLWtleQ==" not in json.dumps(prompt, ensure_ascii=False)