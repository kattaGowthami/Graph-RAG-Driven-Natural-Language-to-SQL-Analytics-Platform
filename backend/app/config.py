from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]

ProviderName = Literal["ollama", "openai", "gemini", "anthropic", "groq", "openrouter", "openai_compatible"]
AgentName = Literal["router", "sql", "chart", "insight"]
AGENTS: tuple[AgentName, ...] = ("router", "sql", "chart", "insight")


class Settings(BaseSettings):
    """All runtime configuration. Values come from environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Graph RAG–Driven Natural Language to SQL Analytics Platform"
    environment: Literal["dev", "prod", "test"] = "dev"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # ------------------------------------------------------------------ databases
    # App database: users, sessions, messages, runs, agent steps, feedback
    app_database_url: str = "postgresql+psycopg://app_user:app_pass@localhost:5432/analytics_app"
    # Domain database, admin role: used only by the Postgres loader script
    domain_admin_url: str = "postgresql+psycopg://sc_admin:sc_admin_pass@localhost:5432/supply_chain"
    # Domain database, read-only connection used to run generated SQL. Any SQLAlchemy URL works:
    #   postgresql+psycopg://...   mysql+pymysql://...   sqlite:///path/to.db   mssql+pyodbc://...
    domain_readonly_url: str = "postgresql+psycopg://sc_reader:sc_reader_pass@localhost:5432/supply_chain"
    domain_schema: str | None = "supply_chain"  # None/empty for databases without schemas (e.g. SQLite)
    domain_dialect: str | None = None  # sqlglot dialect override; inferred from the URL when empty

    # ------------------------------------------------------------------ LLM providers
    # Default provider for every agent; override per agent with ROUTER_PROVIDER, SQL_PROVIDER, ...
    llm_provider: ProviderName = "ollama"
    router_provider: ProviderName | None = None
    sql_provider: ProviderName | None = None
    chart_provider: ProviderName | None = None
    insight_provider: ProviderName | None = None

    # Model name per agent, in the naming of that agent's provider
    router_model: str = "qwen2.5:3b"
    sql_model: str = "qwen2.5-coder:7b"
    chart_model: str = "qwen2.5:3b"
    insight_model: str = "qwen2.5:3b"

    llm_temperature: float = 0.0
    llm_timeout_s: float = 180.0
    llm_max_retries: int = 2
    llm_max_tokens: int = 4096
    # auto = best default per provider; or force json_schema / function_calling / json_mode
    llm_structured_method: Literal["auto", "json_schema", "function_calling", "json_mode"] = "auto"

    # Provider credentials / endpoints (placeholders: fill only the ones you use)
    ollama_base_url: str = "http://localhost:11434"
    llm_num_ctx: int = 8192  # Ollama context window
    # Thinking ("reasoning") models such as qwen3 / qwen3.5 / deepseek-r1 write long hidden reasoning before
    # answering: slow on a CPU. auto = switch it off for those model families; on/off = force.
    ollama_think: Literal["auto", "on", "off"] = "auto"
    ollama_max_tokens: int = Field(1200, ge=200)  # stops a local model that repeats itself forever
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None  # e.g. Azure/OpenAI proxy; empty = api.openai.com
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("GEMINI_API_KEY",
                                                                                         "GOOGLE_API_KEY"))
    anthropic_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Any other OpenAI-compatible server (GitHub Models, Together, vLLM, LM Studio, DeepSeek, ...)
    openai_compatible_base_url: str | None = None
    openai_compatible_api_key: SecretStr | None = None

    # ------------------------------------------------------------------ agent behaviour
    schema_context_mode: Literal["full", "graph_rag"] = "full"
    max_sql_attempts: int = Field(3, ge=1, le=6)
    query_timeout_ms: int = 15_000
    max_result_rows: int = 1_000
    history_turns: int = 3
    memory_min_score: float = 0.56  # how close in meaning a past answer must be; tuned for nomic-embed-text

    # "Today" for relative dates such as "last month": auto (latest date in the column below) | today | YYYY-MM-DD
    data_as_of: str = "auto"
    data_as_of_column: str = "invoices.invoice_date"

    # ------------------------------------------------------------------ login
    # Signs login tokens. Empty = a new random key at every start (everyone has to log in again after a restart).
    auth_secret: SecretStr | None = None
    auth_token_hours: int = Field(12, ge=1, le=24 * 30)
    allow_signup: bool = True  # false: only people on the employee list can create an account

    # ------------------------------------------------------------------ data changes (human approval)
    # Connection with INSERT/UPDATE/DELETE rights, used only to preview and apply approved changes. PostgreSQL only.
    # Empty = the app stays fully read-only.
    domain_write_url: str | None = None
    max_change_rows: int = Field(50, ge=1, le=500)  # a request touching more rows is refused
    allow_self_approval: bool = False  # true: an admin may approve their own request (single-person demos)

    metadata_dir: Path = BACKEND_DIR / "metadata"

    # ------------------------------------------------------------------ Graph RAG (SCHEMA_CONTEXT_MODE=graph_rag)
    # Where the metadata knowledge graph lives: neo4j (Aura / local Neo4j) or memory (in-process, for tests/demos)
    graph_store: Literal["neo4j", "memory"] = "neo4j"
    neo4j_uri: str | None = None  # e.g. neo4j+s://xxxx.databases.neo4j.io
    neo4j_username: str = "neo4j"
    neo4j_password: SecretStr | None = None
    neo4j_database: str | None = None  # empty = the server's default database
    # Embeddings for semantic search over the graph; "none" = keyword (full-text) search only
    embedding_provider: Literal["none", "ollama", "openai", "gemini"] = "ollama"
    embedding_model: str = "nomic-embed-text"
    # Retrieval knobs
    graph_rag_seed_k: int = Field(15, ge=1, le=100)  # nodes taken from each search (keyword, vector)
    graph_rag_max_tables: int = Field(4, ge=1, le=20)  # tables picked from search hits (join bridges come on top)
    graph_rag_table_threshold: float = Field(0.35, ge=0, le=1)  # keep tables scoring >= this share of the best
    graph_rag_columns_per_table: int = Field(3, ge=0, le=50)  # extra most-similar columns described per table
    graph_rag_fallback_full: bool = True  # if the graph is unreachable, fall back to the full schema
    # Few-shot: show the SQL agent this many similar solved questions (metadata/examples.yaml) found in the graph.
    # Needs embeddings. 0 = off.
    graph_rag_examples_k: int = Field(2, ge=0, le=10)
    graph_rag_example_min_score: float = Field(0.85, ge=0, le=1)  # Neo4j cosine score, 0..1 (1 = identical)

    @field_validator(
        "router_provider", "sql_provider", "chart_provider", "insight_provider", "openai_api_key", "openai_base_url",
        "gemini_api_key", "anthropic_api_key", "groq_api_key", "openrouter_api_key", "openai_compatible_base_url",
        "openai_compatible_api_key", "domain_schema", "domain_dialect", "neo4j_uri", "neo4j_password",
        "neo4j_database", "auth_secret", "domain_write_url",
        mode="before",
    )
    @classmethod
    def _empty_is_none(cls, v: object) -> object:
        """`KEY=` in .env means "not set"."""
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("data_as_of")
    @classmethod
    def _valid_as_of(cls, v: str) -> str:
        v = v.strip().lower() or "auto"
        if v not in ("auto", "today"):
            date.fromisoformat(v)  # raises a clear error for anything else
        return v

    def agent_provider(self, agent: AgentName) -> ProviderName:
        return getattr(self, f"{agent}_provider") or self.llm_provider

    def agent_model(self, agent: AgentName) -> str:
        return getattr(self, f"{agent}_model")


@lru_cache
def get_settings() -> Settings:
    return Settings()
