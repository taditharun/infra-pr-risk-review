from dataclasses import dataclass
import os
from pathlib import Path
import re


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    model: str = "gemini-3.5-flash-lite"
    embedding_model: str = "gemini-embedding-001"
    dimensions: int = 768
    timeout_ms: int = 10000
    attempts: int = 1
    max_input_tokens: int = 8192
    max_output_tokens: int = 512
    daily_requests: int = 5
    monthly_requests: int = 50
    monthly_tokens: int = 100000
    monthly_micro_usd: int = 1000000
    cache_seconds: int = 86400
    top_k: int = 2
    min_similarity: float = 0.2
    state_path: Path = Path(".infraguard/state.sqlite3")
    index_path: Path = Path(".infraguard/index")

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ConfigurationError("AI enabled must be a boolean.")
        if not re.fullmatch(r"gemini-[0-9.]+-flash-lite(?:-[a-z0-9-]+)?", self.model):
            raise ConfigurationError("A Gemini Flash-Lite model is required.")
        if not re.fullmatch(r"gemini-embedding-[a-z0-9-]+", self.embedding_model):
            raise ConfigurationError("Invalid embedding model configuration.")
        bounds = {"dimensions": (128, 3072), "timeout_ms": (100, 30000),
                  "attempts": (1, 2), "max_input_tokens": (256, 32768),
                  "max_output_tokens": (64, 2048), "daily_requests": (0, 100),
                  "monthly_requests": (0, 1000), "monthly_tokens": (0, 1000000),
                  "monthly_micro_usd": (0, 2000000), "cache_seconds": (1, 86400),
                  "top_k": (1, 3)}
        for field, (lower, upper) in bounds.items():
            value = getattr(self, field)
            if type(value) is not int or not lower <= value <= upper:
                raise ConfigurationError("AI limits are outside their supported bounds.")
        if not 0 <= self.min_similarity <= 1:
            raise ConfigurationError("Invalid retrieval threshold.")

    @classmethod
    def from_env(cls):
        enabled = os.getenv("INFRAGUARD_AI_ENABLED", "false").lower()
        if enabled not in {"true", "false"}:
            raise ConfigurationError("INFRAGUARD_AI_ENABLED must be true or false.")
        values = {"enabled": enabled == "true"}
        for field in ("model", "embedding_model", "dimensions", "timeout_ms", "attempts",
                      "max_input_tokens", "max_output_tokens", "daily_requests", "monthly_requests",
                      "monthly_tokens", "monthly_micro_usd", "cache_seconds", "top_k",
                      "min_similarity", "state_path", "index_path"):
            name = "GEMINI_MODEL" if field == "model" else (
                "GEMINI_EMBEDDING_MODEL" if field == "embedding_model" else "INFRAGUARD_AI_" + field.upper())
            raw = os.getenv(name)
            if raw is not None:
                try:
                    if field.endswith("_path"):
                        values[field] = Path(raw)
                    elif field == "min_similarity":
                        values[field] = float(raw)
                    elif field in {"model", "embedding_model"}:
                        values[field] = raw
                    else:
                        values[field] = int(raw)
                except ValueError:
                    raise ConfigurationError("Invalid AI configuration value.") from None
        return cls(**values)
