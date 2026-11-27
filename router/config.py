"""Configuration loader and typed settings for model-router."""

from pathlib import Path
from typing import Optional
import os
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr


class ModelTierConfig(BaseModel):
    """Configuration for a specific model tier."""
    model: str
    cost_units: int = Field(gt=0)


class Settings(BaseModel):
    """Application settings loaded from config.yaml and environment."""
    cheap: ModelTierConfig
    expensive: ModelTierConfig
    budget_units: int = Field(default=2100, gt=0)
    safety_cap_units: int = Field(default=1900, gt=0)
    max_concurrency: int = Field(default=6, gt=0)
    time_limit_sec: int = Field(default=600, gt=0)
    max_escalations: int = Field(default=75, ge=0)
    groq_api_key: Optional[SecretStr] = None

    def get_groq_api_key(self) -> Optional[str]:
        """Return the raw Groq API key string without exposing it in repr."""
        if self.groq_api_key is not None:
            return self.groq_api_key.get_secret_value()
        return None


def load_settings(
    config_path: Optional[str | Path] = None,
    env_path: Optional[str | Path] = None,
) -> Settings:
    """Load settings from config.yaml and environment variables (.env)."""
    if env_path is not None:
        load_dotenv(dotenv_path=env_path)
    else:
        load_dotenv()

    base_dir = Path(__file__).resolve().parent.parent
    path = Path(config_path) if config_path else (base_dir / "config.yaml")

    if not path.exists():
        raise FileNotFoundError(f"Config file not found at {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    api_key = os.getenv("GROQ_API_KEY")
    if api_key:
        data["groq_api_key"] = api_key

    return Settings(**data)
