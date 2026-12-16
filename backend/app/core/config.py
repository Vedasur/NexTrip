"""Application settings via pydantic-settings."""

from functools import lru_cache
from typing import Literal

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

    # Database
    database_url: str = (
        "postgresql+asyncpg://nextrip:nextrip@localhost:5432/nextrip"
    )
    # Sync DSN for Alembic and LangGraph checkpointer (psycopg)
    database_url_sync: str = "postgresql://nextrip:nextrip@localhost:5432/nextrip"

    # Flight scout cron
    flight_scout_cron_hour: int = 6
    flight_scraper_integration: Literal["none", "brightdata", "searchapi"] = "none"
    brightdata_zone: str | None = None
    searchapi_api_key: SecretStr | None = None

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

    # Shared gateway (Discord bot → backend /v1)
    gateway_base_url: str = "http://backend:8000"

    # Discord channel adapter
    discord_enabled: bool = False
    discord_bot_token: SecretStr | None = None
    # Comma-separated snowflake ids; empty = allow all
    discord_allowed_guild_ids: str = ""
    discord_allowed_channel_ids: str = ""
    discord_reply_in_threads: bool = True
    discord_request_timeout: float = Field(default=600.0, gt=0.0)
    # Min seconds between Discord message edits while streaming (rate-limit friendly).
    discord_stream_edit_interval: float = Field(default=1.5, gt=0.2)

    @field_validator("langfuse_environment")
    @classmethod
    def _reject_reserved_langfuse_prefix(cls, value: str) -> str:
        if value.startswith("langfuse"):
            raise ValueError('must not start with "langfuse"')
        return value

    def parse_id_set(self, raw: str) -> set[int]:
        """Parse a comma-separated list of Discord snowflake ids."""
        ids: set[int] = set()
        for part in raw.split(","):
            token = part.strip()
            if not token:
                continue
            ids.add(int(token))
        return ids

    @property
    def discord_guild_allowlist(self) -> set[int]:
        return self.parse_id_set(self.discord_allowed_guild_ids)

    @property
    def discord_channel_allowlist(self) -> set[int]:
        return self.parse_id_set(self.discord_allowed_channel_ids)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
