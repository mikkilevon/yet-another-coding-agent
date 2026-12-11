"""Harness settings from .env. The secrets stay out of os.environ, so commands never see them."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).parent.parent
ENV_FILE = ROOT / ".env"


@dataclass(frozen=True)
class Settings:
    base_url: str
    api_key: str
    temporal_address: str
    temporal_namespace: str


def _required(dotenv: Mapping[str, str | None], name: str) -> str:
    value = dotenv.get(name)
    if not value:
        raise ValueError(f"{name} is not set. Add it to .env")
    return value


def settings_from(dotenv: Mapping[str, str | None], environ: Mapping[str, str]) -> Settings:
    """Build settings from the .env values. Temporal settings may also come from the environment."""
    return Settings(
        base_url=_required(dotenv, "LITELLM_BASE_URL"),
        api_key=_required(dotenv, "LITELLM_API_KEY"),
        temporal_address=(
            dotenv.get("TEMPORAL_ADDRESS") or environ.get("TEMPORAL_ADDRESS") or "localhost:7233"
        ),
        temporal_namespace=(
            dotenv.get("TEMPORAL_NAMESPACE") or environ.get("TEMPORAL_NAMESPACE") or "default"
        ),
    )


def load_settings(env_file: Path = ENV_FILE) -> Settings:
    return settings_from(dotenv_values(env_file), os.environ)
