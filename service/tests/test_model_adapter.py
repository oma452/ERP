"""Model adapter: mocked HTTP only, never a live endpoint or a real key."""
from __future__ import annotations

import io
import json
import urllib.error

import pytest
from app.query import model_adapter
from app.query.model_adapter import ModelConfig, generate_sql


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._body


def completion(sql: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": sql}}]}).encode("utf-8")


def openai_config() -> ModelConfig:
    return ModelConfig(
        provider="openai-compatible",
        base_url="https://model.example.com/v1/",
        api_key="test-key",
        model="test-model",
        timeout_seconds=3.5,
    )


def test_successful_completion_is_parsed_and_request_is_well_formed(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        seen["headers"] = dict(request.header_items())
        seen["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(completion("  SELECT code FROM item  "))

    monkeypatch.setattr(model_adapter.urllib.request, "urlopen", fake_urlopen)
    result = generate_sql("list items", "item(code)", openai_config())
    assert result.ok is True
    assert result.sql == "SELECT code FROM item"
    assert result.error is None
    assert seen["url"] == "https://model.example.com/v1/chat/completions"
    assert seen["timeout"] == 3.5
    assert seen["headers"]["Authorization"] == "Bearer test-key"
    assert seen["payload"]["model"] == "test-model"
    assert seen["payload"]["temperature"] == 0
    assert "item(code)" in seen["payload"]["messages"][1]["content"]


def test_ollama_needs_no_api_key_and_sends_no_auth_header(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["headers"] = dict(request.header_items())
        return FakeResponse(completion("SELECT name FROM warehouse"))

    monkeypatch.setattr(model_adapter.urllib.request, "urlopen", fake_urlopen)
    config = ModelConfig(provider="ollama", base_url="http://localhost:11434/v1", model="qwen")
    assert config.status()[0] is True
    result = generate_sql("warehouses", "warehouse(name)", config)
    assert result.ok is True
    assert "Authorization" not in seen["headers"]


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b'{"choices": []}',
        b'{"choices": [{"message": {}}]}',
        b'{"choices": [{"message": {"content": 42}}]}',
        b"[]",
    ],
)
def test_malformed_completion_shape_is_an_error_result(monkeypatch, body):
    monkeypatch.setattr(
        model_adapter.urllib.request, "urlopen", lambda request, timeout: FakeResponse(body)
    )
    result = generate_sql("q", "item(code)", openai_config())
    assert result.ok is False
    assert result.sql is None
    assert "unexpected response shape" in result.error


def test_non_json_body_is_an_error_result(monkeypatch):
    monkeypatch.setattr(
        model_adapter.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse(b"<html>not json</html>"),
    )
    result = generate_sql("q", "item(code)", openai_config())
    assert result.ok is False
    assert "could not be reached" in result.error


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.HTTPError("https://model.example.com", 500, "Server Error", {}, io.BytesIO(b"boom")),
        urllib.error.URLError("connection refused"),
        TimeoutError("timed out"),
    ],
)
def test_http_and_connection_errors_are_error_results(monkeypatch, exc):
    def raising(request, timeout):
        raise exc

    monkeypatch.setattr(model_adapter.urllib.request, "urlopen", raising)
    result = generate_sql("q", "item(code)", openai_config())
    assert result.ok is False
    assert result.sql is None
    assert "could not be reached" in result.error


@pytest.mark.parametrize(
    "config, fragment",
    [
        (ModelConfig(), "disabled"),
        (ModelConfig(provider="other"), "unknown ERP_QUERY_MODEL"),
        (ModelConfig(provider="ollama", model="qwen"), "ERP_QUERY_MODEL_BASE_URL is not set"),
        (ModelConfig(provider="ollama", base_url="http://x"), "ERP_QUERY_MODEL_NAME is not set"),
        (
            ModelConfig(provider="openai-compatible", base_url="http://x", model="m"),
            "ERP_QUERY_MODEL_API_KEY is not set",
        ),
    ],
)
def test_incomplete_config_never_calls_out(monkeypatch, config, fragment):
    def forbidden(request, timeout):  # pragma: no cover - must not run
        raise AssertionError("urlopen called with unusable config")

    monkeypatch.setattr(model_adapter.urllib.request, "urlopen", forbidden)
    usable, message = config.status()
    assert usable is False
    assert fragment in message
    result = generate_sql("q", "item(code)", config)
    assert result.ok is False
    assert fragment in result.error


def test_config_from_env_strips_and_lowercases_provider(monkeypatch):
    monkeypatch.setenv("ERP_QUERY_MODEL", " Ollama ")
    monkeypatch.setenv("ERP_QUERY_MODEL_BASE_URL", " http://localhost:11434/v1 ")
    monkeypatch.setenv("ERP_QUERY_MODEL_NAME", " qwen ")
    monkeypatch.delenv("ERP_QUERY_MODEL_API_KEY", raising=False)
    config = ModelConfig.from_env()
    assert config.provider == "ollama"
    assert config.base_url == "http://localhost:11434/v1"
    assert config.model == "qwen"
    assert config.enabled is True
    assert config.status() == (True, "model adapter ready: ollama / qwen")
