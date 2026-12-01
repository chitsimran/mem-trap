"""Central settings. Loaded from env / .env; no provider key is ever needed here."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_model: str = "gemini-3.5-flash-lite"
    proxy_url: str = "http://localhost:8787/v1"
    memos_url: str = "http://localhost:8000"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "12345678"
    neo4j_db: str = "neo4j"
    top_k: int = 5
    agent_temperature: float = 0.7
    judge_temperature: float = 0.0
    results_dir: Path = Path("results")
    llm_log_path: Path = Path("logs/llm_calls.jsonl")


def get_settings() -> Settings:
    return Settings()
