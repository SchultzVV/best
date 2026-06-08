from __future__ import annotations

from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── API ──────────────────────────────────────────────────────────────────
    API_KEY: str = Field(..., description="Chave de autenticação obrigatória (X-API-Key)")
    PORT: int = 8001
    CORS_ORIGINS: list[str] = ["*"]

    # ── LLM ──────────────────────────────────────────────────────────────────
    LLM_PROVIDER: str = "openai"       # openai | groq | anthropic | gemini | hsmart
    LLM_API_KEY: str = ""              # obrigatório para providers externos; ignorado no hsmart
    LLM_MODEL: str = ""                # "" = usa o default do provider
    LLM_TIMEOUT: float = 10.0          # segundos
    HSMART_URL: str = "http://localhost:5005"  # usado quando LLM_PROVIDER=hsmart

    # ── Thresholds do motor de triagem ───────────────────────────────────────
    THRESHOLD_APROVACAO: float = 70.0
    THRESHOLD_REPROVACAO: float = 30.0


def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
