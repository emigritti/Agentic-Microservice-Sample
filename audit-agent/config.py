from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ANTHROPIC_API_KEY: str
    AUDIT_API_URL: str = "http://audit-mock-api:8007"
    AGENT_MODEL: str = "claude-opus-4-6"
    LOG_LEVEL: str = "INFO"
    THINKING_BUDGET: int = 8000

    class Config:
        env_file = ".env"


settings = Settings()
