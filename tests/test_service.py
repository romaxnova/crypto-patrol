"""End-to-end scan orchestration and caching."""

import pytest

from cryptopatrol import service
from cryptopatrol.addresses import InvalidAddressError

ADDRESS = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"


def test_scan_returns_a_complete_report(app):
    with app.app_context():
        report = service.scan(ADDRESS, use_cache=False)
    assert report["address"] == ADDRESS.lower()
    assert set(report) >= {"risk", "findings", "activity", "counterparties", "graph", "watchlist"}


def test_scan_validates_before_doing_any_work(app):
    with app.app_context(), pytest.raises(InvalidAddressError):
        service.scan("not-an-address")


def test_counterparties_are_capped_by_configuration(app):
    app.config["MAX_COUNTERPARTIES_RETURNED"] = 2
    with app.app_context():
        report = service.scan(ADDRESS, use_cache=False)
    assert len(report["counterparties"]) <= 2
    # The cap is on what is returned, not on what was analysed.
    assert report["counterparties_total"] >= len(report["counterparties"])


def test_cache_returns_the_same_result_and_marks_it(app):
    app.config["SCAN_CACHE_TTL_SECONDS"] = 600
    with app.app_context():
        first = service.scan(ADDRESS)
        second = service.scan(ADDRESS)
    assert first["cached"] is False
    assert second["cached"] is True
    assert first["risk"]["score"] == second["risk"]["score"]


def test_cache_can_be_bypassed(app):
    app.config["SCAN_CACHE_TTL_SECONDS"] = 600
    with app.app_context():
        service.scan(ADDRESS)
        assert service.scan(ADDRESS, use_cache=False)["cached"] is False


def test_report_is_json_serialisable(app):
    import json

    with app.app_context():
        json.dumps(service.scan(ADDRESS, use_cache=False))
