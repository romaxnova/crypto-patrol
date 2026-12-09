"""Database models.

Three tables carry the whole domain:

``SanctionedAddress``
    The watchlist a scan is screened against. Rows are sourced from a named
    list (OFAC SDN, or the bundled demo fixture) and always record where they
    came from so an analyst can audit a hit.
``AddressLabel``
    Attribution — mapping an address to a known entity such as an exchange or a
    mixer. Separate from sanctions because "this is Binance" is a fact about
    ownership, not a legal designation.
``ScanCache``
    Completed scan payloads, keyed by address, so repeat lookups do not burn
    API rate limit.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import Index

from .extensions import db


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


#: Risk weight applied to any counterparty carrying this category.
CATEGORY_RISK = {
    "sanctions": 100,
    "terrorist_financing": 100,
    "ransomware": 95,
    "darknet_market": 90,
    "mixer": 75,
    "scam": 70,
    "stolen_funds": 70,
    "high_risk_exchange": 55,
    "gambling": 30,
    "bridge": 15,
    "exchange": 10,
    "defi": 5,
    "unknown": 0,
}


class SanctionedAddress(db.Model):
    """A single wallet address appearing on a sanctions or watch list."""

    __tablename__ = "sanctioned_addresses"

    id = db.Column(db.Integer, primary_key=True)
    #: Always stored lowercase; normalise before querying.
    address = db.Column(db.String(42), nullable=False, index=True)
    #: Asset symbol as published by the list (ETH, XBT, USDT…).
    asset = db.Column(db.String(16), nullable=False, default="ETH")
    entity_name = db.Column(db.String(512), nullable=False)
    #: Sanctions programme, e.g. "CYBER2" or "DPRK3".
    program = db.Column(db.String(255))
    #: Which list this came from: "OFAC_SDN", "DEMO_FIXTURE", …
    source_list = db.Column(db.String(64), nullable=False, index=True)
    #: Stable identifier within the source list (OFAC's ent_num, for instance).
    source_ref = db.Column(db.String(64))
    category = db.Column(db.String(64), nullable=False, default="sanctions")
    listed_on = db.Column(db.Date)
    notes = db.Column(db.Text)
    imported_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("address", "source_list", name="uq_sanctioned_address_list"),
        Index("ix_sanctioned_address_lookup", "address", "source_list"),
    )

    @property
    def is_demo(self) -> bool:
        """True when this row is synthetic fixture data, not a real designation."""
        return self.source_list == "DEMO_FIXTURE"

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "asset": self.asset,
            "entity_name": self.entity_name,
            "program": self.program,
            "source_list": self.source_list,
            "source_ref": self.source_ref,
            "category": self.category,
            "listed_on": self.listed_on.isoformat() if self.listed_on else None,
            "is_demo": self.is_demo,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<SanctionedAddress {self.address} {self.entity_name!r}>"


class AddressLabel(db.Model):
    """Attribution of an address to a known real-world entity."""

    __tablename__ = "address_labels"

    id = db.Column(db.Integer, primary_key=True)
    address = db.Column(db.String(42), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    #: One of the keys in :data:`CATEGORY_RISK`.
    category = db.Column(db.String(64), nullable=False, default="unknown")
    entity_type = db.Column(db.String(64))
    source = db.Column(db.String(64), nullable=False, default="manual")
    updated_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "name": self.name,
            "category": self.category,
            "entity_type": self.entity_type,
            "source": self.source,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AddressLabel {self.address} {self.name!r}>"


class ScanCache(db.Model):
    """A completed scan result, stored so repeat lookups skip the upstream API."""

    __tablename__ = "scan_cache"

    id = db.Column(db.Integer, primary_key=True)
    address = db.Column(db.String(42), nullable=False, index=True)
    provider = db.Column(db.String(32), nullable=False)
    payload_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("address", "provider", name="uq_scan_cache_address_provider"),
    )

    @property
    def payload(self) -> dict:
        return json.loads(self.payload_json)

    @payload.setter
    def payload(self, value: dict) -> None:
        self.payload_json = json.dumps(value, separators=(",", ":"))

    def age_seconds(self, now: datetime | None = None) -> float:
        created = self.created_at
        if created.tzinfo is None:  # SQLite round-trips naive datetimes
            created = created.replace(tzinfo=timezone.utc)
        return ((now or _utcnow()) - created).total_seconds()
