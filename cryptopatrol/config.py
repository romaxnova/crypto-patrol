"""Application configuration, resolved entirely from the environment.

The previous version hardcoded a live Etherscan key and a Postgres URI complete
with the owner-role password. Everything secret now comes from the environment
and the repository ships only defaults that are safe to publish.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class Config:
    """Base configuration shared by every environment."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-not-for-production")

    # SQLite keeps the app runnable straight after clone; set DATABASE_URL to a
    # postgresql:// URI in production.
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'cryptopatrol.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    #: "demo" serves deterministic synthetic chain data and needs no API key or
    #: network; "etherscan" talks to the live Etherscan V2 API.
    CHAIN_PROVIDER = os.environ.get("CHAIN_PROVIDER", "demo").strip().lower()
    ETHERSCAN_API_KEY = os.environ.get("ETHERSCAN_API_KEY", "")
    ETHERSCAN_BASE_URL = os.environ.get(
        "ETHERSCAN_BASE_URL", "https://api.etherscan.io/v2/api"
    )
    ETHERSCAN_CHAIN_ID = _int("ETHERSCAN_CHAIN_ID", 1)

    #: Etherscan's free tier allows 5 calls/second; stay under it by default.
    ETHERSCAN_RATE_LIMIT_PER_SECOND = float(
        os.environ.get("ETHERSCAN_RATE_LIMIT_PER_SECOND", "4")
    )
    ETHERSCAN_TIMEOUT_SECONDS = _int("ETHERSCAN_TIMEOUT_SECONDS", 20)

    #: Hard ceilings so one request can never make the server work forever.
    MAX_TRANSACTIONS_PER_SCAN = _int("MAX_TRANSACTIONS_PER_SCAN", 2000)
    MAX_PAGES_PER_ENDPOINT = _int("MAX_PAGES_PER_ENDPOINT", 10)
    MAX_COUNTERPARTIES_RETURNED = _int("MAX_COUNTERPARTIES_RETURNED", 25)

    #: Seconds a completed scan stays cached. Chain history is append-only, so a
    #: short cache costs little accuracy and saves a lot of rate limit.
    SCAN_CACHE_TTL_SECONDS = _int("SCAN_CACHE_TTL_SECONDS", 900)

    #: Per-IP throttle on the scanning endpoints.
    RATE_LIMIT_REQUESTS = _int("RATE_LIMIT_REQUESTS", 30)
    RATE_LIMIT_WINDOW_SECONDS = _int("RATE_LIMIT_WINDOW_SECONDS", 60)

    JSON_SORT_KEYS = False


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    CHAIN_PROVIDER = "demo"
    SCAN_CACHE_TTL_SECONDS = 0
    RATE_LIMIT_REQUESTS = 10_000


def resolve(name: str | None = None) -> type[Config]:
    if (name or os.environ.get("FLASK_CONFIG", "")).strip().lower() in {"test", "testing"}:
        return TestConfig
    return Config
