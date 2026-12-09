"""The chain-data interface every provider implements.

Screening logic talks only to :class:`ChainProvider`, so the live Etherscan
client and the offline demo generator are interchangeable. Providers are
responsible for paginating, rate limiting and normalising; everything upstream
receives plain :class:`Transfer` records with values already scaled out of wei.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

#: Transfer kinds, in the order a report should present them.
KIND_EXTERNAL = "external"
KIND_INTERNAL = "internal"
KIND_TOKEN = "erc20"


class ProviderError(RuntimeError):
    """Upstream chain data could not be retrieved."""


class RateLimitedError(ProviderError):
    """The upstream API refused the request because of rate limiting."""


@dataclass(frozen=True, slots=True)
class Transfer:
    """One value movement, normalised across every endpoint we read.

    ``value`` is already divided by the asset's decimals, so an ERC-20 with 6
    decimals and a native ETH transfer with 18 are directly comparable within
    their own asset. ``is_error`` marks a reverted transaction: it appears in
    Etherscan's ``txlist`` but moved no value, so screening must exclude it.
    """

    tx_hash: str
    block_number: int
    timestamp: int
    sender: str
    recipient: str
    value: Decimal
    asset: str = "ETH"
    decimals: int = 18
    kind: str = KIND_EXTERNAL
    is_error: bool = False
    contract_address: str | None = None

    @property
    def moved_value(self) -> bool:
        """True when this transfer actually shifted a non-zero amount."""
        return not self.is_error and self.value > 0


@dataclass
class AccountSnapshot:
    """Everything a scan needs about one address."""

    address: str
    balance_eth: Decimal = Decimal(0)
    transfers: list[Transfer] = field(default_factory=list)
    #: True when the provider stopped early at a configured ceiling, meaning the
    #: transfer list is a prefix of the wallet's real history rather than all of it.
    truncated: bool = False
    total_seen: int = 0
    provider: str = "unknown"
    notes: list[str] = field(default_factory=list)


class ChainProvider(Protocol):
    """Source of on-chain account data."""

    name: str

    def fetch_account(self, address: str) -> AccountSnapshot:
        """Return balance and normalised transfer history for ``address``."""
        ...


def sum_by_asset(transfers: Iterable[Transfer]) -> dict[str, Decimal]:
    """Total moved value per asset symbol, ignoring reverted transactions."""
    totals: dict[str, Decimal] = {}
    for transfer in transfers:
        if not transfer.moved_value:
            continue
        totals[transfer.asset] = totals.get(transfer.asset, Decimal(0)) + transfer.value
    return totals
