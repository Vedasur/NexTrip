"""Discord bot settings via pydantic-settings."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class BotSettings(BaseSettings):
    """Runtime configuration for the Discord channel adapter."""

    model_config = SettingsConfigDict(
        env_file=(".env", "bot/.env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    log_level: str = "INFO"
    backend_api_key: SecretStr = SecretStr("changeme")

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
def get_settings() -> BotSettings:
    """Return a cached BotSettings instance."""
    return BotSettings()
