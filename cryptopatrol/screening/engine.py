"""Risk scoring and counterparty analysis.

This is the part the original application never had: it declared
``risk_category`` and ``sanctions_list`` columns, named a route
``sanction_screener``, and then only ever drew a graph of who sent ETH to whom.
Nothing was screened against anything.

The model here is deliberately simple and explainable, because a compliance
analyst has to be able to defend a rating:

1. If the scanned wallet is itself on a list, that is a direct hit and nothing
   else matters.
2. Otherwise, risk comes from *counterparty exposure*: how much of this
   wallet's value moved to or from addresses that are listed or labelled risky.
3. Exposure is measured as a share of volume **within each asset** and the
   worst asset is taken. Summing ETH and USDT into one number would be
   meaningless without price data, and inventing a price is worse than
   admitting we do not have one.
4. Scores combine with ``1 - Π(1 - wᵢ)`` so several moderate exposures
   accumulate without any single one saturating the scale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ..chain.base import AccountSnapshot, Transfer
from ..models import CATEGORY_RISK

#: Score thresholds, highest first.
RATING_BANDS = [
    (80, "CRITICAL"),
    (60, "HIGH"),
    (35, "MEDIUM"),
    (10, "LOW"),
    (0, "MINIMAL"),
]

#: Categories that warrant an explicit callout even at low exposure.
ALERT_CATEGORIES = {
    "sanctions",
    "terrorist_financing",
    "ransomware",
    "darknet_market",
    "stolen_funds",
    "mixer",
}


def rating_for(score: float) -> str:
    for threshold, label in RATING_BANDS:
        if score >= threshold:
            return label
    return "MINIMAL"


@dataclass
class Counterparty:
    """One address this wallet transacted with, with everything known about it."""

    address: str
    name: str = "Unattributed"
    category: str = "unknown"
    entity_type: str | None = None
    sanctioned: bool = False
    sanction_details: list[dict] = field(default_factory=list)
    tx_count: int = 0
    first_seen: int | None = None
    last_seen: int | None = None
    #: asset -> {"sent": Decimal, "received": Decimal}
    volumes: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    #: Largest share of any single asset's volume that ran through this address.
    exposure_share: float = 0.0
    risk_contribution: float = 0.0

    def record(self, transfer: Transfer, outbound: bool) -> None:
        self.tx_count += 1
        bucket = self.volumes.setdefault(
            transfer.asset, {"sent": Decimal(0), "received": Decimal(0)}
        )
        bucket["sent" if outbound else "received"] += transfer.value

        ts = transfer.timestamp
        if ts:
            self.first_seen = ts if self.first_seen is None else min(self.first_seen, ts)
            self.last_seen = ts if self.last_seen is None else max(self.last_seen, ts)

    @property
    def total_by_asset(self) -> dict[str, Decimal]:
        return {a: v["sent"] + v["received"] for a, v in self.volumes.items()}

    @property
    def risk_weight(self) -> int:
        """The higher of the sanctions weight and the attribution weight."""
        base = CATEGORY_RISK.get(self.category, 0)
        return max(base, CATEGORY_RISK["sanctions"]) if self.sanctioned else base

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "name": self.name,
            "category": self.category,
            "entity_type": self.entity_type,
            "sanctioned": self.sanctioned,
            "sanction_details": self.sanction_details,
            "tx_count": self.tx_count,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "volumes": {
                asset: {
                    "sent": float(vals["sent"]),
                    "received": float(vals["received"]),
                    "total": float(vals["sent"] + vals["received"]),
                }
                for asset, vals in sorted(self.volumes.items())
            },
            "exposure_share": round(self.exposure_share * 100, 2),
            "risk_weight": self.risk_weight,
            "risk_contribution": round(self.risk_contribution, 2),
        }


@dataclass
class ScanResult:
    """The complete outcome of screening one address."""

    address: str
    provider: str
    balance_eth: Decimal
    score: float
    rating: str
    directly_sanctioned: bool
    own_sanctions: list[dict]
    counterparties: list[Counterparty]
    findings: list[dict]
    totals_by_asset: dict[str, Decimal]
    transfer_count: int
    counted_transfers: int
    reverted_transfers: int
    truncated: bool
    notes: list[str]
    demo_data: bool

    def to_dict(self, limit: int | None = None) -> dict:
        shown = self.counterparties[:limit] if limit else self.counterparties
        return {
            "address": self.address,
            "provider": self.provider,
            "demo_data": self.demo_data,
            "balance_eth": float(self.balance_eth),
            "risk": {
                "score": round(self.score, 1),
                "rating": self.rating,
                "directly_sanctioned": self.directly_sanctioned,
                "own_sanctions": self.own_sanctions,
            },
            "findings": self.findings,
            "activity": {
                "transfers_analysed": self.counted_transfers,
                "transfers_returned": self.transfer_count,
                "reverted_excluded": self.reverted_transfers,
                "history_truncated": self.truncated,
                "unique_counterparties": len(self.counterparties),
                "volume_by_asset": {
                    a: float(v) for a, v in sorted(self.totals_by_asset.items())
                },
            },
            "counterparties": [c.to_dict() for c in shown],
            "counterparties_total": len(self.counterparties),
            "notes": self.notes,
        }


class ScreeningEngine:
    """Turns a chain snapshot plus watchlist lookups into a risk assessment."""

    def __init__(self, watchlist_lookup, label_lookup) -> None:
        """
        Args:
            watchlist_lookup: callable(list[str]) -> {address: [sanction dicts]}
            label_lookup: callable(list[str]) -> {address: label dict}
        """
        self._watchlist_lookup = watchlist_lookup
        self._label_lookup = label_lookup

    def screen(self, snapshot: AccountSnapshot) -> ScanResult:
        address = snapshot.address.lower()

        counterparties: dict[str, Counterparty] = {}
        totals: dict[str, Decimal] = {}
        counted = reverted = 0

        for transfer in snapshot.transfers:
            if transfer.is_error:
                reverted += 1
                continue
            if transfer.value <= 0:
                continue

            sender, recipient = transfer.sender.lower(), transfer.recipient.lower()
            if sender == address and recipient == address:
                continue  # self-transfer: no counterparty, no exposure
            if sender == address:
                other, outbound = recipient, True
            elif recipient == address:
                other, outbound = sender, False
            else:
                continue  # not ours (defensive: providers should not return these)

            counted += 1
            totals[transfer.asset] = totals.get(transfer.asset, Decimal(0)) + transfer.value
            counterparties.setdefault(other, Counterparty(address=other)).record(
                transfer, outbound
            )

        self._annotate(address, counterparties)
        own_sanctions = self._watchlist_lookup([address]).get(address, [])

        for cp in counterparties.values():
            cp.exposure_share = self._exposure_share(cp, totals)
            cp.risk_contribution = (cp.risk_weight / 100.0) * cp.exposure_share * 100

        ordered = sorted(
            counterparties.values(),
            key=lambda c: (c.risk_contribution, c.exposure_share, c.tx_count),
            reverse=True,
        )

        score = self._score(ordered)
        directly_sanctioned = bool(own_sanctions)
        if directly_sanctioned:
            score = 100.0

        return ScanResult(
            address=address,
            provider=snapshot.provider,
            balance_eth=snapshot.balance_eth,
            score=score,
            rating=rating_for(score),
            directly_sanctioned=directly_sanctioned,
            own_sanctions=own_sanctions,
            counterparties=ordered,
            findings=self._findings(directly_sanctioned, own_sanctions, ordered, snapshot),
            totals_by_asset=totals,
            transfer_count=len(snapshot.transfers),
            counted_transfers=counted,
            reverted_transfers=reverted,
            truncated=snapshot.truncated,
            notes=list(snapshot.notes),
            demo_data=snapshot.provider == "demo",
        )

    # -- internals ---------------------------------------------------------

    def _annotate(self, address: str, counterparties: dict[str, Counterparty]) -> None:
        """Attach watchlist hits and attribution labels to each counterparty."""
        if not counterparties:
            return
        keys = list(counterparties)
        hits = self._watchlist_lookup(keys)
        labels = self._label_lookup(keys)

        for key, cp in counterparties.items():
            label = labels.get(key)
            if label:
                cp.name = label.get("name") or cp.name
                cp.category = label.get("category") or cp.category
                cp.entity_type = label.get("entity_type")

            sanctions = hits.get(key) or []
            if sanctions:
                cp.sanctioned = True
                cp.sanction_details = sanctions
                # A designation overrides a benign attribution: being listed is
                # the more important fact about the address.
                if CATEGORY_RISK.get(cp.category, 0) < CATEGORY_RISK["sanctions"]:
                    cp.category = sanctions[0].get("category") or "sanctions"
                if cp.name == "Unattributed":
                    cp.name = sanctions[0].get("entity_name") or "Listed entity"

    @staticmethod
    def _exposure_share(cp: Counterparty, totals: dict[str, Decimal]) -> float:
        """Worst per-asset share of wallet volume attributable to ``cp``."""
        worst = 0.0
        for asset, amount in cp.total_by_asset.items():
            denominator = totals.get(asset, Decimal(0))
            if denominator > 0:
                worst = max(worst, float(amount / denominator))
        return min(worst, 1.0)

    @staticmethod
    def _score(counterparties: list[Counterparty]) -> float:
        """Combine exposures as ``1 - Π(1 - wᵢ)``, capped at 100."""
        residual = 1.0
        for cp in counterparties:
            # Both factors are already bounded to [0, 1], so weight is too and
            # a full-weight, full-exposure counterparty correctly drives the
            # score to exactly 100 rather than asymptotically near it.
            weight = min(1.0, (cp.risk_weight / 100.0) * cp.exposure_share)
            if weight > 0:
                residual *= 1.0 - weight
        return round(min(100.0, (1.0 - residual) * 100.0), 2)

    @staticmethod
    def _findings(
        directly_sanctioned: bool,
        own_sanctions: list[dict],
        counterparties: list[Counterparty],
        snapshot: AccountSnapshot,
    ) -> list[dict]:
        findings: list[dict] = []

        if directly_sanctioned:
            names = ", ".join(s.get("entity_name", "?") for s in own_sanctions)
            findings.append({
                "severity": "critical",
                "title": "Address appears on a screening list",
                "detail": f"This wallet is listed directly as {names}.",
            })

        flagged = [c for c in counterparties if c.sanctioned]
        if flagged:
            noun = "counterparty" if len(flagged) == 1 else "counterparties"
            findings.append({
                "severity": "critical",
                "title": f"{len(flagged)} listed {noun}",
                "detail": "Direct value transfer with: "
                          + ", ".join(f"{c.name} ({c.address[:10]}\u2026)" for c in flagged[:5]),
            })

        for category in ("mixer", "ransomware", "darknet_market", "stolen_funds"):
            matches = [c for c in counterparties if c.category == category and not c.sanctioned]
            if matches:
                share = max(c.exposure_share for c in matches) * 100
                findings.append({
                    "severity": "high" if share >= 10 else "medium",
                    "title": f"Exposure to {category.replace('_', ' ')}",
                    "detail": f"{len(matches)} "
                              f"{'counterparty' if len(matches) == 1 else 'counterparties'}, "
                              f"up to {share:.1f}% of volume in a single asset.",
                })

        if snapshot.truncated:
            findings.append({
                "severity": "info",
                "title": "Partial history",
                "detail": "Transfer history was truncated at the configured ceiling, "
                          "so this assessment covers recent activity only.",
            })

        if not findings:
            findings.append({
                "severity": "info",
                "title": "No listed counterparties found",
                "detail": "No transfer touched an address on the loaded screening lists.",
            })
        return findings


def build_graph(result: ScanResult, limit: int = 25) -> list[dict]:
    """Cytoscape elements for ``result``.

    Node ids use the same normalised lowercase address the edges reference. The
    old implementation used the raw user-typed (possibly checksummed) address
    for the centre node while edges pointed at lowercase ids, so every edge
    silently failed to bind whenever anyone pasted a checksummed address.
    """
    centre = result.address
    elements: list[dict] = [{
        "data": {
            "id": centre,
            "label": "Scanned wallet",
            "kind": "subject",
            "rating": result.rating,
            "sanctioned": result.directly_sanctioned,
        }
    }]

    for cp in result.counterparties[:limit]:
        elements.append({
            "data": {
                "id": cp.address,
                "label": cp.name,
                "kind": "counterparty",
                "category": cp.category,
                "sanctioned": cp.sanctioned,
                "risk_weight": cp.risk_weight,
            }
        })
        for asset, vals in cp.volumes.items():
            if vals["sent"] > 0:
                elements.append({"data": {
                    "id": f"{centre}->{cp.address}:{asset}",
                    "source": centre, "target": cp.address,
                    "label": f"{vals['sent']:.4f} {asset}",
                    "direction": "out", "sanctioned": cp.sanctioned,
                }})
            if vals["received"] > 0:
                elements.append({"data": {
                    "id": f"{cp.address}->{centre}:{asset}",
                    "source": cp.address, "target": centre,
                    "label": f"{vals['received']:.4f} {asset}",
                    "direction": "in", "sanctioned": cp.sanctioned,
                }})
    return elements
