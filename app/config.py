from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AgentVerse"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://agentverse:agentverse@localhost:5433/agentverse"
    redis_url: str = "redis://localhost:6379/0"
    event_stream_name: str = "agentverse:events"
    outbox_poll_interval_seconds: float = 1.0
    webhook_secret: str = "replace-with-a-long-random-secret"
    admin_api_key: SecretStr | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
