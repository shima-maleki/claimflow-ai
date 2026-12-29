from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    model_name: str = "claude-sonnet-5-5"
    checkpoint_db: str = "claimflow.db"
    llm_max_retries: int = 2  # Anthropic SDK retries (backoff + jitter) for 429/5xx/network
    llm_timeout_s: float = 60.0  # per request; the SDK default would be 600
    max_claim_retries: int = 3  # manual retries of a failed claim before it needs an operator
    # Public-demo safeguards. ALL OFF by default, so the application behaves exactly as before unless they are set.
    session_isolation: bool = False  # SESSION_ISOLATION=1: each browser session sees and can act on only its own claims
    max_claim_chars: int = 0  # MAX_CLAIM_CHARS: longest claim text accepted (0 = no limit)
    max_request_bytes: int = 0  # MAX_REQUEST_BYTES: largest request body accepted (0 = no limit)
    max_claims_per_session: int = 0  # MAX_CLAIMS_PER_SESSION (0 = no limit; needs session isolation)
    max_total_claims: int = 0  # MAX_TOTAL_CLAIMS stored at once (0 = no limit)
    rate_limit_requests_per_minute: int = 0  # RATE_LIMIT_REQUESTS_PER_MINUTE per client (0 = off); /health is exempt
    rate_limit_writes_per_minute: int = 0  # RATE_LIMIT_WRITES_PER_MINUTE: POST requests per client
    rate_limit_global_writes_per_minute: int = 0  # RATE_LIMIT_GLOBAL_WRITES_PER_MINUTE: POST requests in total
    demo_ttl_minutes: int = 0  # DEMO_TTL_MINUTES: delete claims older than this (0 = never)
    demo_cleanup_interval_s: int = 60


settings = Settings()
