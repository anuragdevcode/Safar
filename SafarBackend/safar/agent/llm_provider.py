"""Replaceable LLM provider interface keeping Sarvam 105B decoupled from the harness."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import llm_model


@dataclass(frozen=True)
class ToolCallRequest:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""
    # Kept strictly for backward dataclass compatibility; AgentHarness NEVER trusts this field
    # for authorization — explicit confirmation comes solely from trusted host state.
    confirmed: bool = False


@dataclass(frozen=True)
class LLMResponse:
    text: str = ""
    structured: dict[str, Any] | None = None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    model: str = "catalog"
    raw: Any = None


class LLMProvider(Protocol):
    """Common contract for any chat/decision model plugged into the agent harness."""

    name: str

    async def generate_structured(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 500,
    ) -> LLMResponse: ...

    async def stream_text(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 400,
    ) -> AsyncIterator[str]: ...


class SarvamLLMProvider:
    """Adapter wrapping ``AsyncSarvamAI`` (defaults to ``sarvam-105b-conversations``)."""

    def __init__(self, client: Any, model: str | None = None) -> None:
        self._client = client
        self.name = model or llm_model()

    async def generate_structured(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 500,
    ) -> LLMResponse:
        res = await self._client.chat.completions(
            model=self.name,
            temperature=temperature,
            max_tokens=max_tokens,
            messages=messages,
            response_format={"type": "json_object"},
            request_options={"max_retries": 0},
        )
        content = (res.choices[0].message.content or "").strip() if res.choices else ""
        structured: dict[str, Any] | None = None
        tool_calls: list[ToolCallRequest] = []
        if content:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                structured = parsed
                raw_calls = parsed.get("toolCalls") or parsed.get("tool_calls") or []
                if isinstance(raw_calls, list):
                    for idx, item in enumerate(raw_calls):
                        if isinstance(item, dict) and isinstance(item.get("name"), str):
                            args = item.get("arguments") or item.get("args") or {}
                            tool_calls.append(
                                ToolCallRequest(
                                    name=item["name"],
                                    arguments=args if isinstance(args, dict) else {},
                                    call_id=str(item.get("id") or f"call_{idx}"),
                                )
                            )
        return LLMResponse(
            text=content, structured=structured, tool_calls=tool_calls, model=self.name
        )

    async def stream_text(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 400,
    ) -> AsyncIterator[str]:
        response = await self._client.chat.completions(
            model=self.name,
            messages=messages,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
            request_options={"max_retries": 0},
        )
        async for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content:
                yield str(chunk.choices[0].delta.content)


class NullLLMProvider:
    """Offline/catalog placeholder when Sarvam is disabled."""

    name = "catalog"

    async def generate_structured(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 500,
    ) -> LLMResponse:
        return LLMResponse(model=self.name)

    async def stream_text(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 400,
    ) -> AsyncIterator[str]:
        if False:  # pragma: no cover - async generator marker
            yield ""
