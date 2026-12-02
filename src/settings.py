"""Application configuration and policy loaders."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_POLICY_PATH = BASE_DIR / "config" / "policy.yml"
DEFAULT_BLOCKLIST_PATH = BASE_DIR / "config" / "blocklist.yml"


class Settings(BaseSettings):
    """Environment-backed runtime settings with startup validation."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["local", "staging", "production", "test"] = "local"
    log_level: str = "INFO"

    database_url: str = Field(..., min_length=1)
    database_pool_min_size: int = Field(default=1, ge=1)
    database_pool_max_size: int = Field(default=5, ge=1)

    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemini-2.5-flash-lite"
    openrouter_max_tokens: int = Field(default=1024, ge=128, le=8192)
    llm_timeout_seconds: int = Field(default=30, ge=5, le=120)

    max_pdf_mb: int = Field(default=5, ge=1, le=20)
    max_pdf_pages: int = Field(default=20, ge=1, le=100)
    max_pdf_chars: int = Field(default=40000, ge=1000)
    extraction_confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    name_match_threshold: float = Field(default=92.0, ge=0.0, le=100.0)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must start with postgresql:// or postgres://")
        return cleaned

    @field_validator("openrouter_base_url", "openrouter_model")
    @classmethod
    def strip_strings(cls, value: str) -> str:
        return value.strip()

    @field_validator("openrouter_api_key")
    @classmethod
    def strip_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        cleaned = value.get_secret_value().strip()
        return SecretStr(cleaned) if cleaned else None

    @field_validator("database_pool_max_size")
    @classmethod
    def validate_pool_bounds(cls, value: int, info: object) -> int:
        min_size = getattr(info, "data", {}).get("database_pool_min_size", 1)
        if value < min_size:
            raise ValueError("DATABASE_POOL_MAX_SIZE must be >= DATABASE_POOL_MIN_SIZE")
        return value


class PolicyThresholds(BaseModel):
    doc_classification_confidence: float = 0.80
    extraction_confidence: float = 0.80
    legal_name_fuzzy_pass: float = 92.0
    legal_name_fuzzy_review: float = 85.0
    bank_holder_fuzzy_pass: float = 92.0
    blocklist_name_review: float = 90.0


class PolicyLimits(BaseModel):
    max_pdf_mb: int = 5
    max_pdf_pages: int = 20
    max_pdf_chars: int = 40000
    account_min_digits: int = 9
    account_max_digits: int = 18


class PolicyConfig(BaseModel):
    policy_version: str
    country_scope: str = "IN"
    thresholds: PolicyThresholds
    limits: PolicyLimits
    mandatory_checks: list[str]


class BlocklistSeedEntry(BaseModel):
    match_type: Literal["PAN", "GSTIN", "LEGAL_NAME"]
    match_value: str
    reason_code: str
    reason: str
    active: bool = True


class BlocklistConfig(BaseModel):
    entries: list[BlocklistSeedEntry] = Field(default_factory=list)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated Settings."""
    return Settings()


def load_policy(path: Path = DEFAULT_POLICY_PATH) -> PolicyConfig:
    """Load deterministic policy thresholds and mandatory check codes."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return PolicyConfig.model_validate(raw)


def load_blocklist(path: Path = DEFAULT_BLOCKLIST_PATH) -> BlocklistConfig:
    """Load synthetic internal blocklist seed entries."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return BlocklistConfig.model_validate(raw)
