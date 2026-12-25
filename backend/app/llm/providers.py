"""Concrete model clients. Add a provider = subclass LangChainClient (or LLMClient) and register it in factory.py."""

from __future__ import annotations

from typing import ClassVar

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from app.llm.base import LangChainClient, StructuredMethod


def _secret(v: SecretStr | None) -> str | None:
    return v.get_secret_value() if v else None


# Ollama model families that "think" before answering (OLLAMA_THINK=auto switches thinking off for them)
THINKING_FAMILIES = ("qwen3", "deepseek-r1", "magistral", "phi4-reasoning", "cogito")


class OllamaClient(LangChainClient):
    """Local open-source models via Ollama (no key)."""

    provider = "ollama"
    default_method: ClassVar[StructuredMethod] = "json_schema"

    def build_chat_model(self, model: str) -> BaseChatModel:
        from langchain_ollama import ChatOllama

        s = self.settings
        extra = {}
        think = s.ollama_think
        if think == "auto" and model.lower().startswith(THINKING_FAMILIES):
            think = "off"
        if think in ("on", "off"):
            extra["reasoning"] = think == "on"
        # Small models can get stuck repeating themselves. The timeout does not catch that (it only limits the wait for
        # the next word), so cap the answer length. Thinking needs more room.
        limit = s.llm_max_tokens if think == "on" else min(s.ollama_max_tokens, s.llm_max_tokens)
        return ChatOllama(model=model, base_url=s.ollama_base_url, temperature=s.llm_temperature,
                          num_ctx=s.llm_num_ctx, num_predict=limit, client_kwargs={"timeout": s.llm_timeout_s}, **extra)

    def describe_error(self, label: str, e: Exception) -> str:
        if isinstance(e, httpx.ConnectError) or "connect" in str(e).lower():
            return f"Cannot reach Ollama at {self.settings.ollama_base_url}. Is `ollama serve` running?"
        if "not found" in str(e):
            return f"{label}: model not downloaded. Run `ollama pull {label.split(':', 1)[1]}`."
        return super().describe_error(label, e)

    def available_models(self) -> list[str] | None:
        resp = httpx.get(f"{self.settings.ollama_base_url}/api/tags", timeout=3)
        resp.raise_for_status()
        names = [m["name"] for m in resp.json().get("models", [])]
        return names + [n.removesuffix(":latest") for n in names if n.endswith(":latest")]


class OpenAIClient(LangChainClient):
    """OpenAI (api.openai.com, or a proxy/Azure-compatible endpoint via OPENAI_BASE_URL)."""

    provider = "openai"
    default_method: ClassVar[StructuredMethod] = "json_schema"

    def api_key(self) -> str | None:
        return _secret(self.settings.openai_api_key)

    def base_url(self) -> str | None:
        return self.settings.openai_base_url

    def check(self) -> str | None:
        if not self.api_key():
            return f"API key missing. Set {self.provider.upper()}_API_KEY in backend/.env."
        return None

    def build_chat_model(self, model: str) -> BaseChatModel:
        from langchain_openai import ChatOpenAI

        s = self.settings
        return ChatOpenAI(model=model, api_key=self.api_key(), base_url=self.base_url(),
                          temperature=s.llm_temperature, timeout=s.llm_timeout_s, max_retries=s.llm_max_retries,
                          max_tokens=s.llm_max_tokens)


class GroqClient(OpenAIClient):
    """Groq's OpenAI-compatible API (fast hosted Llama / Qwen / etc.)."""

    provider = "groq"
    default_method: ClassVar[StructuredMethod] = "function_calling"  # widest model support on Groq

    def api_key(self) -> str | None:
        return _secret(self.settings.groq_api_key)

    def base_url(self) -> str | None:
        return self.settings.groq_base_url


class OpenRouterClient(OpenAIClient):
    """OpenRouter: one key, hundreds of models (model names like 'google/gemini-2.5-flash')."""

    provider = "openrouter"
    default_method: ClassVar[StructuredMethod] = "function_calling"

    def api_key(self) -> str | None:
        return _secret(self.settings.openrouter_api_key)

    def base_url(self) -> str | None:
        return self.settings.openrouter_base_url


class OpenAICompatibleClient(OpenAIClient):
    """Any server that speaks the OpenAI chat API: GitHub Models, Together, DeepSeek, vLLM, LM Studio, ..."""

    provider = "openai_compatible"
    default_method: ClassVar[StructuredMethod] = "function_calling"

    def api_key(self) -> str | None:
        return _secret(self.settings.openai_compatible_api_key) or "not-needed"

    def base_url(self) -> str | None:
        return self.settings.openai_compatible_base_url

    def check(self) -> str | None:
        if not self.base_url():
            return "OPENAI_COMPATIBLE_BASE_URL is not set in backend/.env."
        return None


class GeminiClient(LangChainClient):
    """Google Gemini via Google AI Studio key."""

    provider = "gemini"
    default_method: ClassVar[StructuredMethod] = "json_schema"

    def check(self) -> str | None:
        if not self.settings.gemini_api_key:
            return "API key missing. Set GEMINI_API_KEY in backend/.env (get one at aistudio.google.com)."
        return None

    def build_chat_model(self, model: str) -> BaseChatModel:
        from langchain_google_genai import ChatGoogleGenerativeAI

        s = self.settings
        return ChatGoogleGenerativeAI(model=model, google_api_key=_secret(s.gemini_api_key),
                                      temperature=s.llm_temperature, timeout=s.llm_timeout_s,
                                      max_retries=s.llm_max_retries)


class AnthropicClient(LangChainClient):
    """Anthropic Claude models."""

    provider = "anthropic"
    default_method: ClassVar[StructuredMethod] = "function_calling"

    def check(self) -> str | None:
        if not self.settings.anthropic_api_key:
            return "API key missing. Set ANTHROPIC_API_KEY in backend/.env."
        return None

    def build_chat_model(self, model: str) -> BaseChatModel:
        from langchain_anthropic import ChatAnthropic

        s = self.settings
        return ChatAnthropic(model=model, api_key=_secret(s.anthropic_api_key), temperature=s.llm_temperature,
                             default_request_timeout=s.llm_timeout_s, max_retries=s.llm_max_retries,
                             max_tokens=s.llm_max_tokens)
