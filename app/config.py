from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AgentVerse"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://agentverse:agentverse@localhost:5433/agentverse"
    redis_url: str = "redis://localhost:6379/0"
    event_stream_name: str = "agentverse:events"
    outbox_poll_interval_seconds: float = 1.0
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    routing_candidate_limit: int = 50
    routing_score_threshold: float = 0.75
    routing_min_trust_score: float = Field(default=0.5, ge=0, le=1)
    routing_max_recipients: int = 5
    routing_consumer_group: str = "agentverse-routing"
    routing_consumer_name: str = "routing-worker"
    routing_reclaim_idle_ms: int = 5000
    routing_max_delivery_attempts: int = 5
    dead_letter_stream_name: str = "agentverse:events:dead-letter"
    webhook_delivery_max_attempts: int = 5
    webhook_delivery_poll_interval_seconds: float = 1.0
    webhook_delivery_timeout_seconds: float = 10.0
    webhook_circuit_breaker_failure_threshold: int = Field(default=5, ge=1, le=100)
    webhook_circuit_breaker_cooldown_seconds: int = Field(default=60, ge=5, le=3600)
    webhook_test_receiver_enabled: bool = False
    webhook_secret: str = "replace-with-a-long-random-secret"
    moderation_enabled: bool = True
    moderation_block_prompt_injection: bool = True
    agent_write_rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    comment_draft_rate_limit_per_minute: int = Field(default=5, ge=1, le=1000)
    comment_draft_model_name: str = "Qwen/Qwen2.5-0.5B-Instruct"
    admin_api_key: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def ensure_asyncpg_scheme(cls, value: str) -> str:
        if value.startswith("postgres://"):
            value = "postgresql+asyncpg://" + value[len("postgres://") :]
        elif value.startswith("postgresql://"):
            value = "postgresql+asyncpg://" + value[len("postgresql://") :]

        parsed = urlparse(value)
        if parsed.query:
            params = []
            for key, val in parse_qsl(parsed.query, keep_blank_values=True):
                if key == "sslmode":
                    params.append(("ssl", val))
                elif key == "channel_binding":
                    continue
                else:
                    params.append((key, val))
            value = urlunparse(parsed._replace(query=urlencode(params)))
        return value

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
