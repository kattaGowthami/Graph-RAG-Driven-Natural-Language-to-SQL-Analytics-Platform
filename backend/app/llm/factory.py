"""Factory: provider name -> LLMClient, and the per-agent router the graph uses."""

from __future__ import annotations

from functools import lru_cache

from pydantic import BaseModel

from app.config import AGENTS, AgentName, Settings, get_settings
from app.llm.base import LLMClient, T
from app.llm.providers import (
    AnthropicClient,
    GeminiClient,
    GroqClient,
    OllamaClient,
    OpenAIClient,
    OpenAICompatibleClient,
    OpenRouterClient,
)
from app.schemas.agents import LLMUsage

PROVIDERS: dict[str, type[LLMClient]] = {
    cls.provider: cls
    for cls in (OllamaClient, OpenAIClient, GeminiClient, AnthropicClient, GroqClient, OpenRouterClient,
                OpenAICompatibleClient)
}


def register_provider(cls: type[LLMClient]) -> type[LLMClient]:
    """Decorator for adding a new provider without touching this file's imports."""
    PROVIDERS[cls.provider] = cls
    return cls


def create_llm_client(provider: str, settings: Settings) -> LLMClient:
    try:
        return PROVIDERS[provider](settings)
    except KeyError:
        raise ValueError(f"Unknown LLM provider '{provider}'. Known: {', '.join(sorted(PROVIDERS))}") from None


class AgentModelRouter:
    """Implements AgentLLM: routes each agent to its configured provider + model (clients are shared)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._clients: dict[str, LLMClient] = {}

    def client(self, agent: AgentName) -> LLMClient:
        provider = self.settings.agent_provider(agent)
        if provider not in self._clients:
            self._clients[provider] = create_llm_client(provider, self.settings)
        return self._clients[provider]

    def describe(self, agent: AgentName) -> str:
        return f"{self.settings.agent_provider(agent)}:{self.settings.agent_model(agent)}"

    def invoke(self, *, agent: AgentName, schema: type[T], system: str, user: str) -> tuple[T, LLMUsage]:
        return self.client(agent).invoke(model=self.settings.agent_model(agent), schema=schema, system=system,
                                         user=user)

    def status(self) -> list[AgentModelStatus]:
        """Configuration status per agent, for /api/health."""
        out: list[AgentModelStatus] = []
        listed: dict[str, list[str] | None | str] = {}
        for agent in AGENTS:
            client = self.client(agent)
            model = self.settings.agent_model(agent)
            problem = client.check()
            if problem is None:
                if client.provider not in listed:
                    try:
                        listed[client.provider] = client.available_models()
                    except Exception as e:  # noqa: BLE001
                        listed[client.provider] = f"cannot reach {client.provider}: {e.__class__.__name__}"
                models = listed[client.provider]
                if isinstance(models, str):
                    problem = models
                elif models is not None and model not in models:
                    problem = f"model '{model}' not available (ollama pull {model})"
            out.append(AgentModelStatus(agent=agent, provider=client.provider, model=model, ok=problem is None,
                                        problem=problem))
        return out


class AgentModelStatus(BaseModel):
    agent: str
    provider: str
    model: str
    ok: bool
    problem: str | None = None


@lru_cache
def get_agent_llm() -> AgentModelRouter:
    return AgentModelRouter(get_settings())
