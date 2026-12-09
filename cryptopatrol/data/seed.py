"""Populate the screening tables."""

from __future__ import annotations

import logging
from pathlib import Path

from ..extensions import db
from ..models import AddressLabel, SanctionedAddress
from . import demo_fixture, ofac

log = logging.getLogger(__name__)


def _upsert_sanctions(rows: list[dict]) -> tuple[int, int]:
    """Insert or refresh watchlist rows, keyed by (address, source_list)."""
    if not rows:
        return 0, 0

    sources = {row["source_list"] for row in rows}
    existing = {
        (row.address, row.source_list): row
        for row in db.session.execute(
            db.select(SanctionedAddress).where(SanctionedAddress.source_list.in_(sources))
        ).scalars()
    }

    created = updated = 0
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["address"], row["source_list"])
        if key in seen:  # one entity can list the same address twice
            continue
        seen.add(key)

        record = existing.get(key)
        if record is None:
            db.session.add(SanctionedAddress(**row))
            created += 1
        else:
            for field, value in row.items():
                setattr(record, field, value)
            updated += 1

    db.session.commit()
    return created, updated


def _upsert_labels(rows: list[dict]) -> tuple[int, int]:
    if not rows:
        return 0, 0

    existing = {
        row.address: row
        for row in db.session.execute(
            db.select(AddressLabel).where(
                AddressLabel.address.in_([r["address"] for r in rows])
            )
        ).scalars()
    }

    created = updated = 0
    for row in rows:
        record = existing.get(row["address"])
        if record is None:
            db.session.add(AddressLabel(**row))
            created += 1
        else:
            for field, value in row.items():
                setattr(record, field, value)
            updated += 1

    db.session.commit()
    return created, updated


def seed_demo() -> dict:
    """Load the synthetic fixture watchlist and labels.

    Safe to run repeatedly, and safe to run alongside real data: fixture rows
    live under their own ``DEMO_FIXTURE`` source list and are labelled as
    synthetic everywhere they surface.
    """
    s_created, s_updated = _upsert_sanctions(demo_fixture.watchlist_rows())
    l_created, l_updated = _upsert_labels(demo_fixture.label_rows())
    log.info("Seeded demo fixtures: %s watchlist, %s labels", s_created, l_created)
    return {
        "source": "DEMO_FIXTURE",
        "sanctions_created": s_created,
        "sanctions_updated": s_updated,
        "labels_created": l_created,
        "labels_updated": l_updated,
    }


def seed_ofac(source: str | Path | None = None) -> dict:
    """Import the OFAC SDN list from ``source`` (a local file) or from OFAC.

    Raises whatever the download or parse raises; the caller decides whether a
    failure is fatal, because an unreachable treasury.gov should not stop a
    developer from running the app.
    """
    records = ofac.load_sdn(source)
    rows = ofac.to_rows(records, evm_only=True)
    created, updated = _upsert_sanctions(rows)
    skipped = len(records) - len(rows)
    log.info(
        "Imported OFAC SDN: %s EVM addresses (%s non-EVM skipped)", len(rows), skipped
    )
    return {
        "source": "OFAC_SDN",
        "records_parsed": len(records),
        "evm_addresses": len(rows),
        "non_evm_skipped": skipped,
        "sanctions_created": created,
        "sanctions_updated": updated,
    }
