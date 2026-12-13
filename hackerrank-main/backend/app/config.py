"""Application configuration and path discovery for AdPilot AI."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve workspace root: c:\hackerrank (parent of backend/)
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Load .env from backend or project root if present
for env_candidate in (BACKEND_DIR / ".env", PROJECT_ROOT / ".env"):
    if env_candidate.exists():
        load_dotenv(env_candidate, override=False)


def _resolve_dir(raw_path: str, default_rel: str) -> Path:
    candidate = Path(raw_path) if raw_path else Path(default_rel)
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()
    return candidate


class Settings(BaseSettings):
    """Runtime settings sourced from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="ADPILOT_",
        extra="ignore",
        case_sensitive=False,
    )

    llm_provider: str = Field(default="auto")
    gemini_model: str = Field(default="gemini-2.5-flash")
    openai_model: str = Field(default="gpt-4o-mini")

    dataset_dir: str = Field(default="./dataset")
    outputs_dir: str = Field(default="./outputs")
    evaluation_dir: str = Field(default="./evaluation")
    docs_dir: str = Field(default="./docs")

    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8000)
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173"
    )

    @property
    def gemini_api_key(self) -> str:
        return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""

    @property
    def openai_api_key(self) -> str:
        return os.getenv("OPENAI_API_KEY") or ""

    @property
    def resolved_dataset_dir(self) -> Path:
        """Discover dataset directory across configured path and standard fallbacks."""
        configured = _resolve_dir(self.dataset_dir, "./dataset")
        if configured.exists():
            return configured
        for fallback in (
            PROJECT_ROOT / "dataset",
            BACKEND_DIR / "dataset",
            PROJECT_ROOT.parent / "dataset",
        ):
            if fallback.exists():
                return fallback.resolve()
        return configured

    @property
    def resolved_outputs_dir(self) -> Path:
        path = _resolve_dir(self.outputs_dir, "./outputs")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_evaluation_dir(self) -> Path:
        path = _resolve_dir(self.evaluation_dir, "./evaluation")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_docs_dir(self) -> Path:
        path = _resolve_dir(self.docs_dir, "./docs")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def active_llm_mode(self) -> tuple[str, str]:
        """Return (provider, model) selected without exposing secrets."""
        pref = (self.llm_provider or "auto").lower().strip()
        if pref == "deterministic":
            return ("deterministic", "rule-scipy-engine")
        if pref == "gemini":
            if self.gemini_api_key:
                return ("gemini", self.gemini_model)
            return ("deterministic", "rule-scipy-engine")
        if pref == "openai":
            if self.openai_api_key:
                return ("openai", self.openai_model)
            return ("deterministic", "rule-scipy-engine")
        # Auto mode
        if self.gemini_api_key:
            return ("gemini", self.gemini_model)
        if self.openai_api_key:
            return ("openai", self.openai_model)
        return ("deterministic", "rule-scipy-engine")

    def masked_status(self) -> dict[str, Any]:
        """Return safe configuration metadata with zero secrets."""
        provider, model = self.active_llm_mode()
        return {
            "llm_provider_configured": self.llm_provider,
            "active_provider": provider,
            "active_model": model,
            "gemini_key_present": bool(self.gemini_api_key),
            "openai_key_present": bool(self.openai_api_key),
            "dataset_dir": str(self.resolved_dataset_dir),
            "outputs_dir": str(self.resolved_outputs_dir),
            "evaluation_dir": str(self.resolved_evaluation_dir),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
