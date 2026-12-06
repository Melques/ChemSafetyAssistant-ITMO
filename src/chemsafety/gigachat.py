"""GigaChat client via native Sber SDK.

Uses GigaChat.chat() with prompt-based messages and parses JSON response.
Structured output is achieved by sending a JSON schema in the system prompt
and parsing the text response with Pydantic.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from chemsafety.config import LLMSettings
from chemsafety.tracing import Tracer

try:
    from gigachat import GigaChat
    from gigachat.models import ChatCompletion
except ImportError:
    GigaChat = None  # type: ignore
    ChatCompletion = None  # type: ignore


@dataclass
class GigaChatResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class GigaChatClient:
    def __init__(self, settings: LLMSettings, tracer: Tracer):
        if GigaChat is None:
            raise RuntimeError("gigachat package is not installed")

        credentials = settings.gigachat_credentials or settings.api_key
        if not credentials:
            raise RuntimeError(
                "не задан GIGACHAT_CREDENTIALS: скопируйте .env.example в .env и заполните GIGACHAT_CREDENTIALS"
            )

        self.settings = settings
        self.tracer = tracer
        self._client = GigaChat(
            credentials=credentials,
            scope=settings.gigachat_scope or "",
            verify_ssl_certs=False,  # GigaChat sandbox often uses self-signed
            patch_httpx_request=False,
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: type[BaseModel] | None = None,
        name: str = "gigachat",
    ) -> GigaChatResult:
        # Build prompt from messages
        system = ""
        user_content = ""
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system = content
            else:
                user_content = content

        # Build request
        request_kwargs: dict[str, Any] = {
            "messages": [
                {"role": "user", "content": user_content},
            ],
            "model": self.settings.model or "GigaChat",
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_tokens,
        }

        # Add system prompt as part of user message
        if system:
            request_kwargs["messages"][0]["content"] = f"{system}\n\n{user_content}"

        # Add JSON schema instruction if structured output requested
        if schema is not None and self.settings.structured_output:
            json_schema = json.dumps(
                schema.model_json_schema(), ensure_ascii=False, indent=2
            )
            request_kwargs["messages"][0]["content"] += (
                f"\n\nВЕРНИ ТОЛЬКО JSON, соответствующий схеме:\n{json_schema}"
            )

        with self.tracer.span("llm", name, model=self.settings.model, messages=messages) as span:
            try:
                response: ChatCompletion = self._client.chat(**request_kwargs)
                text = response.choices[0].message.content if response.choices else ""
                usage = response.usage
                prompt_tokens = usage.prompt_tokens if usage else 0
                completion_tokens = usage.completion_tokens if usage else 0
            except Exception as exc:
                span.update(error=str(exc))
                raise RuntimeError(f"GigaChat API error: {exc}") from exc

            cost = (
                prompt_tokens * self.settings.price_input_per_1m
                + completion_tokens * self.settings.price_output_per_1m
            ) / 1_000_000

            span.update(
                output=text,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost,
            )

        return GigaChatResult(text, prompt_tokens, completion_tokens, cost)
