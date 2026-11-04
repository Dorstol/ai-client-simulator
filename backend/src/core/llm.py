from __future__ import annotations

from functools import cache
from typing import Literal

import anthropic
from anthropic import AsyncAnthropic
from anthropic.types import AssistantMessageParam, MessageParam, UserMessageParam
from beartype import beartype
from pydantic import BaseModel, ConfigDict

from src.core.config import settings
from src.core.exceptions import AppException, NonRetryable

type Effort = Literal["low", "medium", "high", "xhigh", "max"]

# One bounded attempt per call: the SDK default (10 min, 2 extra attempts) would pin a worker
# slot, and the job queue already retries failed jobs with backoff.
REQUEST_TIMEOUT_SECONDS = 60.0
SDK_MAX_RETRIES = 0

# A refusal is a policy decline and max_tokens means a cut-off (usually invalid) JSON reply;
# neither is usable, and asking again with the same input would pay for the same outcome, so the
# job fails without retrying.
UNUSABLE_STOP_REASONS = frozenset({"refusal", "max_tokens", "model_context_window_exceeded"})


class LLMMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Literal["user", "assistant"]
    content: str


class LLMError(AppException):
    def __init__(self, message: str) -> None:
        super().__init__("LLM_ERROR", message, 502)


class LLMResponseUnusable(LLMError, NonRetryable):
    pass


def _to_param(message: LLMMessage) -> MessageParam:
    if message.role == "user":
        return UserMessageParam(role="user", content=message.content)
    return AssistantMessageParam(role="assistant", content=message.content)


@beartype
class LLMClient:
    """Thin wrapper over the Anthropic SDK. Never log prompts or responses: they carry user text."""

    def __init__(
        self,
        sdk: AsyncAnthropic | None = None,
        *,
        model: str | None = None,
        effort: Effort = "low",
    ) -> None:
        self.sdk = sdk or AsyncAnthropic(
            api_key=settings.anthropic_api_key or None,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=SDK_MAX_RETRIES,
        )
        self.model = model or settings.llm_model
        self.effort: Effort = effort

    async def complete(self, system: str, messages: list[LLMMessage], *, max_tokens: int) -> str:
        params = [_to_param(message) for message in messages]
        try:
            response = await self.sdk.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=params,
                output_config={"effort": self.effort},
            )
        except anthropic.APIStatusError as exc:
            # The SDK message can echo request content; keep only the error class and status.
            raise LLMError(
                f"Anthropic request failed: {type(exc).__name__} (status {exc.status_code})"
            ) from exc
        except anthropic.AnthropicError as exc:
            raise LLMError(f"Anthropic request failed: {type(exc).__name__}") from exc
        if response.stop_reason in UNUSABLE_STOP_REASONS:
            raise LLMResponseUnusable(
                f"Anthropic response unusable: stop_reason={response.stop_reason}"
            )
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise LLMError("Anthropic response contained no text")
        return text


@cache
def get_llm_client() -> LLMClient:
    return LLMClient()
