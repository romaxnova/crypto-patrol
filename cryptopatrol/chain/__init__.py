"""Chain data providers."""

from __future__ import annotations

from .base import (
    KIND_EXTERNAL,
    KIND_INTERNAL,
    KIND_TOKEN,
    AccountSnapshot,
    ChainProvider,
    ProviderError,
    RateLimitedError,
    Transfer,
)
from .demo import DemoProvider
from .etherscan import EtherscanProvider

__all__ = [
    "AccountSnapshot",
    "ChainProvider",
    "DemoProvider",
    "EtherscanProvider",
    "KIND_EXTERNAL",
    "KIND_INTERNAL",
    "KIND_TOKEN",
    "ProviderError",
    "RateLimitedError",
    "Transfer",
    "build_provider",
]


def build_provider(config) -> ChainProvider:
    """Construct the provider named by ``config.CHAIN_PROVIDER``."""
    choice = (getattr(config, "CHAIN_PROVIDER", None) or "demo").strip().lower()

    if choice == "demo":
        return DemoProvider(max_transactions=config.MAX_TRANSACTIONS_PER_SCAN)
    if choice == "etherscan":
        return EtherscanProvider(
            api_key=config.ETHERSCAN_API_KEY,
            base_url=config.ETHERSCAN_BASE_URL,
            chain_id=config.ETHERSCAN_CHAIN_ID,
            timeout=config.ETHERSCAN_TIMEOUT_SECONDS,
            rate_limit_per_second=config.ETHERSCAN_RATE_LIMIT_PER_SECOND,
            max_pages=config.MAX_PAGES_PER_ENDPOINT,
            max_transactions=config.MAX_TRANSACTIONS_PER_SCAN,
        )
    raise ProviderError(
        f"Unknown CHAIN_PROVIDER {choice!r}. Valid options are 'demo' and 'etherscan'."
    )
