"""JSON API.

The old ``/get_summary`` built an HTML fragment with an f-string containing the
user-supplied address and returned it inside JSON, which the page then passed to
jQuery's ``.append()`` — and ``.append()`` evaluates any ``<script>`` it is
handed. These endpoints return pure data; the browser renders it with
``textContent``, so markup in an input can never become markup in the page.
"""

from __future__ import annotations

import logging

from flask import Blueprint, current_app, jsonify, request

from .. import repository, service
from ..addresses import InvalidAddressError
from ..chain import ProviderError, RateLimitedError
from .limiter import rate_limited

log = logging.getLogger(__name__)

bp = Blueprint("api", __name__, url_prefix="/api")


def _requested_address() -> str:
    """Read the address from JSON body, form body, or query string."""
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        candidate = payload.get("address")
        if candidate is not None:
            return str(candidate)
    return str(request.form.get("address") or request.args.get("address") or "")


@bp.get("/health")
def health():
    return jsonify({"status": "ok"})


@bp.get("/status")
def status():
    """What the app is configured to do right now."""
    config = current_app.config_object
    stats = repository.watchlist_stats()
    return jsonify({
        "provider": config.CHAIN_PROVIDER,
        "live_data": config.CHAIN_PROVIDER != "demo",
        "chain_id": config.ETHERSCAN_CHAIN_ID,
        "watchlist": stats,
        "limits": {
            "max_transactions_per_scan": config.MAX_TRANSACTIONS_PER_SCAN,
            "max_counterparties_returned": config.MAX_COUNTERPARTIES_RETURNED,
            "cache_ttl_seconds": config.SCAN_CACHE_TTL_SECONDS,
        },
    })


@bp.route("/scan", methods=["GET", "POST"])
@rate_limited
def scan():
    """Screen one address and return the full report."""
    raw = _requested_address()
    if not raw.strip():
        return jsonify({"error": "An Ethereum address is required."}), 400

    try:
        report = service.scan(raw)
    except InvalidAddressError as exc:
        return jsonify({"error": str(exc)}), 400
    except RateLimitedError as exc:
        log.warning("Upstream rate limit: %s", exc)
        return jsonify({
            "error": "The chain data provider is rate limiting us. Try again shortly."
        }), 503
    except ProviderError as exc:
        log.warning("Provider error for %s: %s", raw[:64], exc)
        return jsonify({"error": f"Could not retrieve chain data: {exc}"}), 502
    except Exception:
        log.exception("Unexpected failure scanning %s", raw[:64])
        return jsonify({"error": "An unexpected error occurred during the scan."}), 500

    return jsonify(report)


@bp.route("/graph", methods=["GET", "POST"])
@rate_limited
def graph():
    """Just the Cytoscape elements, for clients that only want the graph."""
    raw = _requested_address()
    if not raw.strip():
        return jsonify({"error": "An Ethereum address is required."}), 400
    try:
        report = service.scan(raw)
    except InvalidAddressError as exc:
        return jsonify({"error": str(exc)}), 400
    except ProviderError as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({"address": report["address"], "elements": report.get("graph", [])})
