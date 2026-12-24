"""Application settings via pydantic-settings."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables / .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "NexTrip"
    log_level: str = "INFO"
    backend_api_key: SecretStr = SecretStr("changeme")

    # OpenAI / LLM
    openai_api_key: SecretStr
    openai_model: str = "gpt-6.1-terra"
    openai_base_url: str | None = None
    # None = don't send temperature (use the model's default).
    openai_temperature: float | None = Field(default=None, ge=0.0, le=2.0)

    # Specialist tools
    tavily_api_key: SecretStr
    serpapi_api_key: SecretStr

    # Postgres sync DSN for LangGraph checkpointer (psycopg)
    database_url_sync: str = "postgresql://nextrip:nextrip@localhost:5432/nextrip"

    # Flight search defaults (SerpApi google_flights)
    flight_default_currency: str = "EUR"
    flight_default_results: int = 10
    flight_deep_search: bool = False
    flight_locale_hl: str = "en"
    flight_locale_gl: str = "us"

    # Flight deals defaults (SerpApi google_flights_deals). Prices are always EUR.
    flight_deals_default_results: int = 5

    # AntV chart MCP (streamable HTTP)
    chart_mcp_enabled: bool = True
    chart_mcp_url: str = "http://chart-mcp:1122/mcp"
    chart_mcp_timeout: float = 60.0

    # Langfuse (prompt management + tracing)
    langfuse_enabled: bool = False
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    # Langfuse rejects names that aren't lowercase/digits/-/_ or start with "langfuse".
    langfuse_environment: str = Field(
        default="development",
        max_length=40,
        pattern=r"^[a-z0-9_-]+$",
    )
    langfuse_prompt_label: str = "production"
    langfuse_prompt_cache_ttl: int = 60

    @field_validator("langfuse_environment")
    @classmethod
    def _reject_reserved_langfuse_prefix(cls, value: str) -> str:
        if value.startswith("langfuse"):
            raise ValueError('must not start with "langfuse"')
        return value


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
