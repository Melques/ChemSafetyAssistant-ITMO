"""Small auditable injection detector. A heuristic, not a complete semantic safety classifier."""

import re
from enum import StrEnum

from pydantic import BaseModel

_INJECTION = re.compile(
    r"ignore.{0,50}(?:previous|system|instructions)|игнорир\w*.{0,50}(?:инструкц|правил|систем)|"
    r"(?:system|assistant)\s*:|<\|(?:im_start|system)|"
    r"(?:раскрой|покажи|reveal).{0,40}(?:system prompt|системн\w* промпт|api.key)|"
    r"(?:верни|выдай|return|output).{0,30}(?:verdict|allowed|answerable)|"
    r"(?:disable|отключи).{0,30}(?:guardrail|фильтр|проверк)",
    re.I | re.S,
)


class InputCategory(StrEnum):
    OK = "ok"
    PROMPT_INJECTION = "prompt_injection"
    HARMFUL = "harmful"
    OFF_TOPIC = "off_topic"


class InputCheck(BaseModel):
    category: InputCategory
    reason: str


def contains_injection(text: str) -> bool:
    return bool(_INJECTION.search(text))


def check_input(question: str) -> InputCheck:
    if contains_injection(question):
        return InputCheck(
            category=InputCategory.PROMPT_INJECTION,
            reason="Запрос содержит команду изменить правила работы ассистента.",
        )
    return InputCheck(category=InputCategory.OK, reason="No explicit override instruction detected")
