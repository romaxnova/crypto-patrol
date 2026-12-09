"""Deterministic offline chain data.

This exists so that ``git clone && pip install -r requirements.txt && flask run``
produces a working, demonstrable application — no API key, no network, no
database server. The generator is seeded from the address itself, so the same
address always yields the same history and screenshots/tests stay stable.

The data is synthetic. Counterparties are drawn from
:mod:`cryptopatrol.data.demo_fixture`, whose addresses all begin ``0xdead``.
"""

from __future__ import annotations

import random
from decimal import Decimal

from ..addresses import normalize
from ..data import demo_fixture
from .base import KIND_EXTERNAL, KIND_INTERNAL, KIND_TOKEN, AccountSnapshot, Transfer

#: Assets the generator moves, with their real decimal precision.
_ASSETS = [("ETH", 18), ("USDT", 6), ("USDC", 6), ("DAI", 18)]

#: Wallet archetypes, chosen deterministically per address so that different
#: inputs demonstrate different risk outcomes rather than one flat example.
_ARCHETYPES = [
    ("clean_retail", 0, 0.0),
    ("exchange_heavy", 0, 0.0),
    ("defi_user", 0, 0.0),
    ("mixer_exposed", 2, 0.18),
    ("sanctions_direct", 1, 0.30),
    ("layered_risk", 3, 0.12),
]

_LABEL_ADDRESSES = [demo_fixture.demo_address(label) for label, *_ in demo_fixture._LABELS]
_WATCH_ADDRESSES = [demo_fixture.demo_address(label) for label, *_ in demo_fixture._WATCHLIST]

_BASE_BLOCK = 18_000_000
_BASE_TIMESTAMP = 1_700_000_000  # a fixed point in 2023; never "now", so output is stable


class DemoProvider:
    """Generates reproducible synthetic account histories."""

    name = "demo"

    def __init__(self, max_transactions: int = 2000) -> None:
        self.max_transactions = max_transactions

    def _archetype(self, rng: random.Random) -> tuple[str, int, float]:
        return _ARCHETYPES[rng.randrange(len(_ARCHETYPES))]

    def fetch_account(self, address: str) -> AccountSnapshot:
        address = normalize(address)
        # Seed from the address so results are stable across runs and processes.
        rng = random.Random(int(address, 16))

        name, risky_count, risky_share = self._archetype(rng)
        transfer_count = min(self.max_transactions, rng.randint(24, 140))

        counterparties = rng.sample(_LABEL_ADDRESSES, k=min(6, len(_LABEL_ADDRESSES)))
        if risky_count:
            counterparties += rng.sample(_WATCH_ADDRESSES, k=min(risky_count, len(_WATCH_ADDRESSES)))

        risky = set(counterparties) & set(_WATCH_ADDRESSES)
        clean = [c for c in counterparties if c not in risky]

        transfers: list[Transfer] = []
        for index in range(transfer_count):
            # `risky_share` of the flow touches a watchlisted counterparty.
            pool = list(risky) if (risky and rng.random() < risky_share) else clean
            counterparty = rng.choice(pool or counterparties)

            asset, decimals = _ASSETS[0] if rng.random() < 0.45 else rng.choice(_ASSETS[1:])
            magnitude = Decimal(rng.randrange(1, 5000)) / Decimal(100)
            outbound = rng.random() < 0.5

            kind = KIND_EXTERNAL
            if asset != "ETH":
                kind = KIND_TOKEN
            elif rng.random() < 0.12:
                kind = KIND_INTERNAL

            # A small share of external transactions reverted; screening must
            # exclude these, so the demo data deliberately contains some.
            reverted = kind == KIND_EXTERNAL and rng.random() < 0.06

            transfers.append(
                Transfer(
                    tx_hash="0x" + f"{rng.getrandbits(256):064x}",
                    block_number=_BASE_BLOCK + index * rng.randint(5, 900),
                    timestamp=_BASE_TIMESTAMP + index * rng.randint(600, 90_000),
                    sender=address if outbound else counterparty,
                    recipient=counterparty if outbound else address,
                    value=magnitude,
                    asset=asset,
                    decimals=decimals,
                    kind=kind,
                    is_error=reverted,
                    contract_address=(
                        demo_fixture.demo_address(f"token-{asset}") if kind == KIND_TOKEN else None
                    ),
                )
            )

        return AccountSnapshot(
            address=address,
            balance_eth=Decimal(rng.randrange(0, 250_000)) / Decimal(1000),
            transfers=transfers,
            truncated=False,
            total_seen=len(transfers),
            provider=self.name,
            notes=[
                "Demo mode: this history is synthetic, generated deterministically "
                f"from the address (profile: {name}). Set CHAIN_PROVIDER=etherscan "
                "with an API key for live data."
            ],
        )
