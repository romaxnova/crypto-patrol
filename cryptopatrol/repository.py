"""Database lookups for screening.

Two things the original got wrong are fixed here:

* It built raw SQL with ``WHERE LOWER(address) IN :addresses`` and passed a
  Python tuple. SQLAlchemy 2.0 cannot expand a tuple into a parameter list
  without ``bindparam(..., expanding=True)``, so that query raised on every
  multi-address call — which was every scan. Using the ORM's ``.in_()`` makes
  expansion automatic.
* Its result dict was keyed by the caller's original-case addresses but filled
  using lowercase keys, so a checksummed address never matched its own row.
  Every key here is normalised lowercase, on both sides.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from .extensions import db
from .models import AddressLabel, SanctionedAddress

#: SQLite caps a statement at 999 bound parameters; stay well under it.
_CHUNK = 500


def _chunked(values: Sequence[str], size: int = _CHUNK) -> Iterable[Sequence[str]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _keys(addresses: Iterable[str]) -> list[str]:
    """Deduplicated, lowercased, non-empty lookup keys."""
    seen: dict[str, None] = {}
    for address in addresses:
        if address:
            seen.setdefault(address.strip().lower(), None)
    return list(seen)


def find_sanctions(addresses: Iterable[str]) -> dict[str, list[dict]]:
    """Map each address to every screening-list entry naming it.

    An address can appear on more than one list, and on one list under several
    programmes, so the value is a list rather than a single row.
    """
    keys = _keys(addresses)
    if not keys:
        return {}

    hits: dict[str, list[dict]] = {}
    for chunk in _chunked(keys):
        rows = db.session.execute(
            db.select(SanctionedAddress).where(SanctionedAddress.address.in_(chunk))
        ).scalars()
        for row in rows:
            hits.setdefault(row.address, []).append(row.to_dict())
    return hits


def find_labels(addresses: Iterable[str]) -> dict[str, dict]:
    """Map each address to its attribution label, when one is known."""
    keys = _keys(addresses)
    if not keys:
        return {}

    labels: dict[str, dict] = {}
    for chunk in _chunked(keys):
        rows = db.session.execute(
            db.select(AddressLabel).where(AddressLabel.address.in_(chunk))
        ).scalars()
        for row in rows:
            labels[row.address] = row.to_dict()
    return labels


def watchlist_stats() -> dict:
    """Counts per source list, for the status endpoint and the UI banner."""
    rows = db.session.execute(
        db.select(
            SanctionedAddress.source_list, db.func.count(SanctionedAddress.id)
        ).group_by(SanctionedAddress.source_list)
    ).all()
    by_list = dict(rows)
    label_count = db.session.execute(
        db.select(db.func.count(AddressLabel.id))
    ).scalar_one()
    return {
        "sanctioned_addresses": sum(by_list.values()),
        "by_source_list": by_list,
        "labelled_addresses": label_count,
        # Demo fixtures are the only rows loaded -> nothing real is being screened.
        "demo_only": bool(by_list) and set(by_list) <= {"DEMO_FIXTURE"},
        "empty": not by_list,
    }
