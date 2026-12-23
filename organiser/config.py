from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    db_path: str = str(PROJECT_ROOT / "data" / "kept.db")
    provider: str = "auto"  # auto | ollama | pollinations | openai | offline
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout: float = 45.0

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv(PROJECT_ROOT / ".env")
        return cls(
            db_path=os.environ.get("KEPT_DB", str(PROJECT_ROOT / "data" / "kept.db")),
            provider=os.environ.get("KEPT_AI_PROVIDER", "auto").strip().lower() or "auto",
            ai_base_url=os.environ.get("KEPT_AI_BASE_URL", "").strip(),
            ai_api_key=os.environ.get("KEPT_AI_API_KEY", "").strip(),
            ai_model=os.environ.get("KEPT_AI_MODEL", "").strip(),
            ai_timeout=float(os.environ.get("KEPT_AI_TIMEOUT", "45")),
        )
