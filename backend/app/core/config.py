from typing import List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    PROJECT_NAME: str = "Medscribe-Verify"
    API_V1_STR: str = "/api"
    DATABASE_URL: str = "sqlite:///./medscribe.db"
    CORS_ORIGINS: List[str] = [
        "http://localhost:8443",
        "http://localhost:5173",
        "http://127.0.0.1:8443",
        "http://127.0.0.1:5173",
    ]
    SESSION_EXPIRE_HOURS: int = 24
    GROQ_API_KEY: str = ""
    DEFAULT_DOCTOR_NAME: str = "Attending Physician"

    # LLM & Whisper Client
    LLM_MODEL: str = "qwen/qwen3.8-27b"
    WHISPER_MODEL: str = "whisper-large-v3"
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    LLM_TIMEOUT_SECONDS: int = 30
    LLM_MAX_ATTEMPTS: int = 4

    # Speaker Diarization
    DIARIZATION_BACKEND: str = "text_llm"
    HF_TOKEN: str = ""
    DIARIZATION_MODEL: str = "pyannote/speaker-diarization-community-1"
    DIARIZATION_MAX_AUDIO_MB: int = 24
    DIARIZATION_NUM_SPEAKERS: int = 2

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return []


settings = Settings()
