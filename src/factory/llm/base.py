"""LLM client protocol and request/response schemas."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field

from factory.models import AgentRole, Citation


class LLMRequest(BaseModel):
    role: AgentRole
    task: str
    system_prompt: str
    user_prompt: str
    spec_id: str = ""
    spec_path: str = ""
    spec_text: str = ""
    revision: int = 1
    iteration: int = 1
    feedback: str = ""
    citations: list[Citation] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    content: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    prompt_tokens: int
    completion_tokens: int
    model: str
    provider: str


class LLMClient(Protocol):
    def generate(self, request: LLMRequest) -> LLMResponse: ...
