"""Embedding clients (text -> vector) for semantic search over the metadata knowledge graph.

Same factory idea as the chat models: EMBEDDING_PROVIDER picks the client, EMBEDDING_MODEL the model.
`create_embedder()` returns None when EMBEDDING_PROVIDER=none (Graph RAG then uses keyword search only).
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings, get_settings


class EmbeddingError(RuntimeError):
    """An embedding call failed (server down, model missing, bad key, ...)."""


class Embedder(Protocol):
    provider: str
    model: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class LangChainEmbedder:
    """Wraps any LangChain `Embeddings` object, adding task prefixes for models that need them."""

    def __init__(self, provider: str, model: str, client) -> None:
        self.provider = provider
        self.model = model
        self._client = client
        # nomic-embed-text is trained with task prefixes; it ranks noticeably better with them.
        nomic = "nomic" in model.lower()
        self._doc_prefix = "search_document: " if nomic else ""
        self._query_prefix = "search_query: " if nomic else ""

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        try:
            return self._client.embed_documents([self._doc_prefix + t for t in texts])
        except Exception as e:  # noqa: BLE001 - provider SDKs raise many different types
            raise EmbeddingError(f"{self.label}: {e}") from e

    def embed_query(self, text: str) -> list[float]:
        try:
            return self._client.embed_query(self._query_prefix + text)
        except Exception as e:  # noqa: BLE001
            raise EmbeddingError(f"{self.label}: {e}") from e


def create_embedder(settings: Settings | None = None) -> LangChainEmbedder | None:
    s = settings or get_settings()
    provider, model = s.embedding_provider, s.embedding_model
    if provider == "none":
        return None
    if provider == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return LangChainEmbedder(provider, model, OllamaEmbeddings(model=model, base_url=s.ollama_base_url))
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        if not s.openai_api_key:
            raise EmbeddingError("EMBEDDING_PROVIDER=openai needs OPENAI_API_KEY.")
        client = OpenAIEmbeddings(model=model, api_key=s.openai_api_key, base_url=s.openai_base_url)
        return LangChainEmbedder(provider, model, client)
    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        if not s.gemini_api_key:
            raise EmbeddingError("EMBEDDING_PROVIDER=gemini needs GEMINI_API_KEY.")
        name = model if model.startswith("models/") else f"models/{model}"
        client = GoogleGenerativeAIEmbeddings(model=name, google_api_key=s.gemini_api_key)
        return LangChainEmbedder(provider, model, client)
    raise EmbeddingError(f"Unknown EMBEDDING_PROVIDER: {provider}")
