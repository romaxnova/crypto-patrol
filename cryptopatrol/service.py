"""Scan orchestration: provider -> screening engine -> cached result."""

from __future__ import annotations

import logging

from flask import current_app

from . import repository
from .addresses import normalize
from .chain import ProviderError, build_provider
from .extensions import db
from .models import ScanCache
from .screening.engine import ScanResult, ScreeningEngine, build_graph

log = logging.getLogger(__name__)


def get_provider():
    """Build (and memoise on the app) the configured chain provider."""
    provider = current_app.extensions.get("chain_provider")
    if provider is None:
        provider = build_provider(current_app.config_object)
        current_app.extensions["chain_provider"] = provider
    return provider


def get_engine() -> ScreeningEngine:
    return ScreeningEngine(repository.find_sanctions, repository.find_labels)


def _cached(address: str, provider_name: str) -> dict | None:
    ttl = current_app.config.get("SCAN_CACHE_TTL_SECONDS", 0)
    if ttl <= 0:
        return None
    entry = db.session.execute(
        db.select(ScanCache).where(
            ScanCache.address == address, ScanCache.provider == provider_name
        )
    ).scalar_one_or_none()
    if entry is None or entry.age_seconds() > ttl:
        return None
    log.debug("Cache hit for %s", address)
    return entry.payload


def _store(address: str, provider_name: str, payload: dict) -> None:
    ttl = current_app.config.get("SCAN_CACHE_TTL_SECONDS", 0)
    if ttl <= 0:
        return
    entry = db.session.execute(
        db.select(ScanCache).where(
            ScanCache.address == address, ScanCache.provider == provider_name
        )
    ).scalar_one_or_none()
    if entry is None:
        entry = ScanCache(address=address, provider=provider_name)
        db.session.add(entry)
    entry.payload = payload
    entry.created_at = db.func.now()
    try:
        db.session.commit()
    except Exception:  # caching is best-effort; never fail a scan over it
        log.warning("Could not write scan cache for %s", address, exc_info=True)
        db.session.rollback()


def scan(address: str, *, use_cache: bool = True) -> dict:
    """Screen ``address`` and return a JSON-ready report.

    Raises:
        InvalidAddressError: the address is malformed.
        ProviderError: chain data could not be retrieved.
    """
    address = normalize(address)
    provider = get_provider()

    if use_cache:
        cached = _cached(address, provider.name)
        if cached is not None:
            cached["cached"] = True
            return cached

    snapshot = provider.fetch_account(address)
    result: ScanResult = get_engine().screen(snapshot)

    payload = result.to_dict(limit=current_app.config["MAX_COUNTERPARTIES_RETURNED"])
    payload["graph"] = build_graph(
        result, limit=current_app.config["MAX_COUNTERPARTIES_RETURNED"]
    )
    payload["watchlist"] = repository.watchlist_stats()
    payload["cached"] = False

    _store(address, provider.name, payload)
    return payload


__all__ = ["scan", "get_provider", "get_engine", "ProviderError"]
