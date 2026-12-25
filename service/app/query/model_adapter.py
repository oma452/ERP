"""Optional text-to-SQL adapter. Off unless the operator turns it on.

Enabled only by environment variables, and never by default:

    ERP_QUERY_MODEL=openai-compatible      # or "ollama"
    ERP_QUERY_MODEL_BASE_URL=http://...
    ERP_QUERY_MODEL_API_KEY=...            # required for openai-compatible
    ERP_QUERY_MODEL_NAME=...

With ERP_QUERY_MODEL unset the service uses the deterministic planner and makes
no outbound call of any kind. When it is set but incomplete, `status()` explains
what is missing so the API can say so cleanly instead of failing.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional, Tuple

PROVIDERS = ("openai-compatible", "ollama")

SYSTEM_PROMPT = (
    "You translate questions about a factory ERP dataset into one read-only SQL "
    "SELECT statement. Use only the tables and columns listed in the schema. "
    "Never write, never use SELECT *, never add comments. Reply with the SQL only."
)


@dataclass(frozen=True)
class ModelConfig:
    provider: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: float = 20.0

    @classmethod
    def from_env(cls) -> "ModelConfig":
        return cls(
            provider=os.environ.get("ERP_QUERY_MODEL", "").strip().lower(),
            base_url=os.environ.get("ERP_QUERY_MODEL_BASE_URL", "").strip(),
            api_key=os.environ.get("ERP_QUERY_MODEL_API_KEY", "").strip(),
            model=os.environ.get("ERP_QUERY_MODEL_NAME", "").strip(),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.provider)

    def status(self) -> Tuple[bool, str]:
        """(usable, message). Never raises, never calls out."""
        if not self.provider:
            return False, "the model adapter is disabled; the deterministic planner is in use"
        if self.provider not in PROVIDERS:
            return False, f"unknown ERP_QUERY_MODEL {self.provider!r}; supported: {', '.join(PROVIDERS)}"
        if not self.base_url:
            return False, "ERP_QUERY_MODEL_BASE_URL is not set"
        if not self.model:
            return False, "ERP_QUERY_MODEL_NAME is not set"
        if self.provider == "openai-compatible" and not self.api_key:
            return False, "ERP_QUERY_MODEL_API_KEY is not set"
        return True, f"model adapter ready: {self.provider} / {self.model}"


@dataclass(frozen=True)
class ModelResult:
    ok: bool
    sql: Optional[str] = None
    error: Optional[str] = None


def generate_sql(question: str, schema_description: str, config: Optional[ModelConfig] = None) -> ModelResult:
    """Ask a configured model for SQL. Returns an error result rather than raising."""
    config = config or ModelConfig.from_env()
    usable, message = config.status()
    if not usable:
        return ModelResult(False, None, message)

    payload = {
        "model": config.model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Schema:\n{schema_description}\n\nQuestion: {question}"},
        ],
    }
    request = urllib.request.Request(
        config.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return ModelResult(False, None, f"the model endpoint could not be reached: {type(exc).__name__}")

    try:
        sql = body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        return ModelResult(False, None, "the model endpoint returned an unexpected response shape")
    return ModelResult(True, sql, None)
