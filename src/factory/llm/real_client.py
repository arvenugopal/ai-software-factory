"""Real LLM gateway reading provider API keys from environment variables."""

from __future__ import annotations

import json
import os

import httpx

from factory.llm.base import LLMRequest, LLMResponse


class LLMConfigurationError(RuntimeError):
    """Raised when real mode is requested without required environment configuration."""


class RealLLMClient:
    """Thin HTTP adapter for Anthropic or OpenAI APIs using env-provided credentials."""

    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.provider = (provider or os.environ.get("FACTORY_LLM_PROVIDER", "anthropic")).lower()
        self.model = model or os.environ.get(
            "FACTORY_LLM_MODEL",
            "claude-sonnet-4-5" if self.provider == "anthropic" else "gpt-4o-mini",
        )
        self.timeout_seconds = timeout_seconds

    def _extract_json(self, text: str) -> dict[str, object]:
        stripped = text.strip()
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            if len(lines) >= 3:
                stripped = "\n".join(lines[1:-1]).strip()
        try:
            parsed = json.loads(stripped)
            return parsed if isinstance(parsed, dict) else {"content": parsed}
        except json.JSONDecodeError:
            return {}

    def generate(self, request: LLMRequest) -> LLMResponse:
        if self.provider == "anthropic":
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                raise LLMConfigurationError(
                    "FACTORY_MODE=real with provider=anthropic requires ANTHROPIC_API_KEY"
                )
            resp = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": self.model,
                    "max_tokens": 2048,
                    "system": request.system_prompt,
                    "messages": [{"role": "user", "content": request.user_prompt}],
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            payload = resp.json()
            text = payload["content"][0]["text"]
            usage = payload.get("usage", {})
            return LLMResponse(
                content=text,
                structured_data=self._extract_json(text),
                prompt_tokens=int(usage.get("input_tokens", 0)),
                completion_tokens=int(usage.get("output_tokens", 0)),
                model=self.model,
                provider="anthropic",
            )

        if self.provider == "openai":
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
            if not api_key:
                raise LLMConfigurationError(
                    "FACTORY_MODE=real with provider=openai requires OPENAI_API_KEY"
                )
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": request.system_prompt},
                        {"role": "user", "content": request.user_prompt},
                    ],
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            payload = resp.json()
            text = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage", {})
            return LLMResponse(
                content=text,
                structured_data=self._extract_json(text),
                prompt_tokens=int(usage.get("prompt_tokens", 0)),
                completion_tokens=int(usage.get("completion_tokens", 0)),
                model=self.model,
                provider="openai",
            )

        raise LLMConfigurationError(f"Unsupported FACTORY_LLM_PROVIDER: {self.provider!r}")
