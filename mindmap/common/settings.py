"""Environment settings and the single rules.yaml loader."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path | None = None) -> dict[str, str]:
    """Read KEY=VALUE lines from .env into os.environ WITHOUT overriding variables already set, so
    `AI_MODE=live make demo` still wins over the file. Empty values are skipped."""
    path = path or ROOT / ".env"
    loaded: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if v and k not in os.environ:
                os.environ[k] = v
                loaded[k] = v
    return loaded


load_dotenv()


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "postgresql://mindmap:mindmap@localhost:5433/mindmap")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    s3_endpoint: str = os.getenv("S3_ENDPOINT", "http://localhost:9000")
    s3_access_key: str = os.getenv("S3_ACCESS_KEY", "minioadmin")
    s3_secret_key: str = os.getenv("S3_SECRET_KEY", "minioadmin")
    s3_bucket_telemetry: str = os.getenv("S3_BUCKET_TELEMETRY", "telemetry")
    s3_bucket_photos: str = os.getenv("S3_BUCKET_PHOTOS", "photos")
    sqs_endpoint: str = os.getenv("SQS_ENDPOINT", "http://localhost:9324")
    sqs_chunk_queue: str = os.getenv("SQS_CHUNK_QUEUE", "chunk-queue")
    sqs_photo_queue: str = os.getenv("SQS_PHOTO_QUEUE", "photo-queue")
    ai_mode: str = os.getenv("AI_MODE", "recorded")  # recorded | live | batch
    ai_model_main: str = os.getenv("AI_MODEL_MAIN", "claude-haiku-5-5")
    ai_model_retry: str = os.getenv("AI_MODEL_RETRY", "claude-sonnet-5-5")


def settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def rules() -> dict:
    with open(ROOT / "config" / "rules.yaml") as f:
        return yaml.safe_load(f)
