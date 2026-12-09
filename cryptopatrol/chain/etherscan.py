"""Etherscan V2 client.

The original code called the V1 host (``api.etherscan.io/api``), which Etherscan
retired in favour of the chain-agnostic V2 endpoint — every request now carries
a ``chainid``. It also paged with an unbounded ``while True`` and no throttling,
so a busy wallet either hit the rate limit or ran past gunicorn's timeout. This
client paginates against hard ceilings, spaces requests to stay inside the free
tier, retries transient failures, and reads all three transfer endpoints rather
than native ETH alone.
"""

from __future__ import annotations

import logging
import threading
import time
from decimal import Decimal

import requests

from ..addresses import normalize
from .base import (
    KIND_EXTERNAL,
    KIND_INTERNAL,
    KIND_TOKEN,
    AccountSnapshot,
    ProviderError,
    RateLimitedError,
    Transfer,
)

log = logging.getLogger(__name__)

#: Etherscan reports these in ``message`` when nothing matched, which is a
#: successful empty result rather than a failure.
_EMPTY_MESSAGES = {"no transactions found", "no records found"}

_RATE_LIMIT_HINTS = ("rate limit", "too many requests", "max calls")


class _Throttle:
    """Spaces calls so bursts stay under a per-second allowance."""

    def __init__(self, per_second: float) -> None:
        self._min_interval = 1.0 / per_second if per_second > 0 else 0.0
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            delay = self._min_interval - (time.monotonic() - self._last)
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


class EtherscanProvider:
    """Reads account data from the Etherscan V2 API."""

    name = "etherscan"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.etherscan.io/v2/api",
        chain_id: int = 1,
        timeout: int = 20,
        rate_limit_per_second: float = 4.0,
        max_pages: int = 10,
        page_size: int = 100,
        max_transactions: int = 2000,
        session: requests.Session | None = None,
    ) -> None:
        if not api_key:
            raise ProviderError(
                "ETHERSCAN_API_KEY is not set. Get a free key at "
                "https://etherscan.io/apis, or run with CHAIN_PROVIDER=demo."
            )
        self.api_key = api_key
        self.base_url = base_url
        self.chain_id = chain_id
        self.timeout = timeout
        self.max_pages = max_pages
        self.page_size = page_size
        self.max_transactions = max_transactions
        self._throttle = _Throttle(rate_limit_per_second)
        # One session for the whole provider: connection reuse matters far more
        # than the per-request aiohttp session the old code created and threw away.
        self._session = session or requests.Session()

    # -- transport ---------------------------------------------------------

    def _call(self, params: dict, *, attempts: int = 3) -> object:
        query = {**params, "chainid": self.chain_id, "apikey": self.api_key}
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            self._throttle.wait()
            try:
                response = self._session.get(
                    self.base_url, params=query, timeout=self.timeout
                )
                response.raise_for_status()
                body = response.json()
            except requests.RequestException as exc:
                last_error = ProviderError(f"Etherscan request failed: {exc}")
            except ValueError as exc:
                last_error = ProviderError(f"Etherscan returned malformed JSON: {exc}")
            else:
                status = str(body.get("status", ""))
                message = str(body.get("message", "")).strip()
                result = body.get("result")

                if status == "1":
                    return result
                if message.lower() in _EMPTY_MESSAGES:
                    return []

                detail = result if isinstance(result, str) else message
                text = str(detail).lower()
                if any(hint in text for hint in _RATE_LIMIT_HINTS):
                    last_error = RateLimitedError(f"Etherscan rate limit hit: {detail}")
                else:
                    # A genuine API-level rejection (bad address, bad key) will
                    # not improve on retry, so surface it immediately.
                    raise ProviderError(f"Etherscan error: {detail or 'unknown error'}")

            if attempt < attempts:
                backoff = 2 ** (attempt - 1)
                log.warning(
                    "Etherscan call failed (attempt %s/%s), retrying in %ss: %s",
                    attempt, attempts, backoff, last_error,
                )
                time.sleep(backoff)

        raise last_error or ProviderError("Etherscan call failed.")

    def _paged(self, action: str, address: str, budget: int) -> tuple[list[dict], bool]:
        """Collect up to ``budget`` records, reporting whether more remain."""
        rows: list[dict] = []
        for page in range(1, self.max_pages + 1):
            if len(rows) >= budget:
                return rows[:budget], True
            batch = self._call(
                {
                    "module": "account",
                    "action": action,
                    "address": address,
                    "startblock": 0,
                    "endblock": 99999999,
                    "page": page,
                    "offset": self.page_size,
                    "sort": "desc",  # newest first, so a truncated scan keeps recent activity
                }
            )
            if not isinstance(batch, list) or not batch:
                return rows, False
            rows.extend(batch)
            if len(batch) < self.page_size:
                return rows[:budget], False
        return rows[:budget], True

    # -- parsing -----------------------------------------------------------

    @staticmethod
    def _scaled(raw: object, decimals: int) -> Decimal:
        try:
            return Decimal(str(raw or 0)) / (Decimal(10) ** decimals)
        except (ArithmeticError, ValueError):
            return Decimal(0)

    @staticmethod
    def _int(raw: object, default: int = 0) -> int:
        try:
            return int(str(raw))
        except (TypeError, ValueError):
            return default

    def _to_transfer(self, row: dict, kind: str) -> Transfer | None:
        sender = (row.get("from") or "").strip().lower()
        recipient = (row.get("to") or "").strip().lower()
        # Contract creations carry an empty ``to``; they move no value to a
        # counterparty, and the old code let the blank string become a graph node.
        if not sender or not recipient:
            return None

        if kind == KIND_TOKEN:
            decimals = self._int(row.get("tokenDecimal"), 18)
            asset = (row.get("tokenSymbol") or "TOKEN").strip()[:16] or "TOKEN"
        else:
            decimals, asset = 18, "ETH"

        return Transfer(
            tx_hash=row.get("hash") or "",
            block_number=self._int(row.get("blockNumber")),
            timestamp=self._int(row.get("timeStamp")),
            sender=sender,
            recipient=recipient,
            value=self._scaled(row.get("value"), decimals),
            asset=asset,
            decimals=decimals,
            kind=kind,
            # ``isError`` only appears on external txs; internal ones report a
            # non-empty ``errCode`` instead.
            is_error=str(row.get("isError", "0")) == "1"
            or bool(str(row.get("errCode", "")).strip()),
            contract_address=(row.get("contractAddress") or None),
        )

    # -- public API --------------------------------------------------------

    def fetch_account(self, address: str) -> AccountSnapshot:
        address = normalize(address)
        snapshot = AccountSnapshot(address=address, provider=self.name)

        balance_raw = self._call(
            {"module": "account", "action": "balance", "address": address, "tag": "latest"}
        )
        snapshot.balance_eth = self._scaled(balance_raw, 18)

        # Split the transaction budget across the three endpoints so a wallet
        # busy in one of them cannot starve the others.
        per_endpoint = max(1, self.max_transactions // 3)
        raw_total = 0
        for action, kind in (
            ("txlist", KIND_EXTERNAL),
            ("txlistinternal", KIND_INTERNAL),
            ("tokentx", KIND_TOKEN),
        ):
            try:
                rows, truncated = self._paged(action, address, per_endpoint)
            except ProviderError as exc:
                # One dead endpoint should degrade the report, not fail the scan.
                log.warning("Etherscan %s failed for %s: %s", action, address, exc)
                snapshot.notes.append(f"{kind} transfers unavailable: {exc}")
                continue

            raw_total += len(rows)
            snapshot.truncated = snapshot.truncated or truncated
            snapshot.transfers.extend(
                t for t in (self._to_transfer(row, kind) for row in rows) if t is not None
            )

        snapshot.total_seen = raw_total
        if snapshot.truncated:
            snapshot.notes.append(
                f"Showing the {raw_total} most recent transfers; this wallet has more history."
            )
        return snapshot
