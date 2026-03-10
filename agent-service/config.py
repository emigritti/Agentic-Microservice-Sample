from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ANTHROPIC_API_KEY: str
    MOCK_API_URL: str = "http://mock-api:8001"
    AGENT_MODEL: str = "claude-opus-4-6"
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"


settings = Settings()
