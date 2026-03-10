from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ANTHROPIC_API_KEY: str
    MOCK_API_URL: str = "http://hitl-mock-api:8009"
    AGENT_MODEL: str = "claude-opus-4-6"
    LOG_LEVEL: str = "INFO"
    MAX_EXECUTION_TIME: int = 120   # hard guardrail: secondi massimi di esecuzione
    HITL_TIMEOUT: int = 300         # secondi di attesa per approvazione umana

    class Config:
        env_file = ".env"


settings = Settings()
