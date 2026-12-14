import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT = Path(__file__).resolve().parents[2]
# The installed app (bodyprot_app.py) keeps its .env next to the user's data, not in the program folder.
ENV_FILE = Path(os.environ.get("BODYPROT_ENV_FILE") or ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    subq_api_key: str = ""
    subq_base_url: str = "https://api.subq.ai/v1"
    subq_model: str = "subq-savant-1.4"

    host: str = "0.0.0.0"
    port: int = 8000
    data_dir: Path = ROOT / "data"
    demo_dir: Path = ROOT / "demo"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    reasoning_effort_extract: str = "high"
    reasoning_effort_chat: str = "low"
    prompt_cache_key: str = "bodyprot-demo-corpus"
    rag_max_tokens: int = 32000
    # SubQ refuses new requests while more than this many input tokens are being processed for one account
    # (HTTP 429 "Concurrent input tokens limit exceeded"). BodyProt queues its requests to stay under it.
    subq_inflight_tokens: int = 5_000_000

    # Savant list prices, USD per 1M tokens, from https://subq.ai/pricing (checked 2026-12-12).
    # SubQ's API returns token counts but no cost, so the Usage view estimates cost from these.
    # Override in .env (PRICE_INPUT_PER_M=...) if SubQ changes them or you have volume pricing.
    price_input_per_m: float = 0.10
    price_cached_input_per_m: float = 0.01
    price_output_per_m: float = 0.50  # reasoning tokens are billed as output
    price_source: str = "https://subq.ai/pricing"
    price_note: str = "List prices. SubQ advertised Savant as free until Dec 13, 2026; your console shows what you were actually charged."

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def _resolve(path: Path) -> Path:
    if path.is_absolute():
        return path
    return (ROOT / path).resolve()


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir = _resolve(settings.data_dir)
    settings.demo_dir = _resolve(settings.demo_dir)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "runs").mkdir(parents=True, exist_ok=True)
    return settings
