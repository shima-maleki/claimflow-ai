from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    model_name: str = "claude-sonnet-5-5"
    checkpoint_db: str = "claimflow.db"
    llm_max_retries: int = 2  # Anthropic SDK retries (backoff + jitter) for 429/5xx/network
    llm_timeout_s: float = 60.0  # per request; the SDK default would be 600
    max_claim_retries: int = 3  # manual retries of a failed claim before it needs an operator


settings = Settings()
