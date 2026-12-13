"""Model-client abstraction.

Every provider implements `LLMClient.invoke(model, schema, system, user)` and returns a validated Pydantic object
plus token/latency usage. Agents never talk to a provider directly; they go through `AgentLLM` (see factory.py),
which picks the right client and model for each agent from settings.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal, Protocol, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.config import AgentName, Settings
from app.schemas.agents import LLMUsage

T = TypeVar("T", bound=BaseModel)
StructuredMethod = Literal["json_schema", "function_calling", "json_mode"]


class LLMError(RuntimeError):
    """Any failure talking to a model: unreachable, auth, unknown model, invalid output."""


class LLMClient(ABC):
    """One provider (Ollama, OpenAI, Gemini, ...)."""

    provider: ClassVar[str]

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def invoke(self, *, model: str, schema: type[T], system: str, user: str) -> tuple[T, LLMUsage]: ...

    def check(self) -> str | None:
        """Cheap configuration check without calling the model. Returns a problem description or None."""
        return None

    def available_models(self) -> list[str] | None:
        """Models the provider reports as available, or None if it cannot be listed cheaply."""
        return None


class LangChainClient(LLMClient):
    """Shared implementation for providers that have a LangChain chat model with structured output."""

    default_method: ClassVar[StructuredMethod] = "json_schema"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._models: dict[str, BaseChatModel] = {}

    @abstractmethod
    def build_chat_model(self, model: str) -> BaseChatModel: ...

    def structured_method(self) -> StructuredMethod:
        m = self.settings.llm_structured_method
        return self.default_method if m == "auto" else m

    def _chat(self, model: str) -> BaseChatModel:
        if model not in self._models:
            self._models[model] = self.build_chat_model(model)
        return self._models[model]

    def invoke(self, *, model: str, schema: type[T], system: str, user: str) -> tuple[T, LLMUsage]:
        if problem := self.check():
            raise LLMError(f"{self.provider}: {problem}")
        label = f"{self.provider}:{model}"
        try:
            runnable = self._chat(model).with_structured_output(
                schema, method=self.structured_method(), include_raw=True
            )
        except Exception as e:  # noqa: BLE001 - provider SDKs raise many types
            raise LLMError(f"Cannot create {label}: {e}") from e

        started = time.perf_counter()
        try:
            out: Any = runnable.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        except Exception as e:  # noqa: BLE001
            raise LLMError(self.describe_error(label, e)) from e
        latency = int((time.perf_counter() - started) * 1000)

        raw = out.get("raw") if isinstance(out, dict) else None
        meta = getattr(raw, "usage_metadata", None) or {}
        usage = LLMUsage(
            model=label,
            prompt_tokens=int(meta.get("input_tokens") or 0),
            completion_tokens=int(meta.get("output_tokens") or 0),
            latency_ms=latency,
        )
        parsed = out.get("parsed") if isinstance(out, dict) else out
        if isinstance(parsed, dict):  # some providers return dicts for json_mode
            parsed = schema.model_validate(parsed)
        if parsed is None:
            content = str(getattr(raw, "content", ""))[:300]
            raise LLMError(f"{label} output did not match {schema.__name__}: {out.get('parsing_error')} | {content}")
        return parsed, usage

    def describe_error(self, label: str, e: Exception) -> str:
        return f"LLM call failed ({label}): {e}"


class AgentLLM(Protocol):
    """What the graph nodes depend on: 'call the model configured for this agent'."""

    def invoke(self, *, agent: AgentName, schema: type[T], system: str, user: str) -> tuple[T, LLMUsage]: ...

    def describe(self, agent: AgentName) -> str: ...
