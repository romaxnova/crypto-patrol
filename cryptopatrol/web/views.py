"""HTML pages."""

from __future__ import annotations

from flask import Blueprint, current_app, render_template

from .. import repository

bp = Blueprint("site", __name__)


@bp.app_context_processor
def inject_runtime_banner():
    """Expose whether the app is running on demo data to every template."""
    config = current_app.config_object
    try:
        stats = repository.watchlist_stats()
    except Exception:  # database not initialised yet
        stats = {"empty": True, "demo_only": False, "sanctioned_addresses": 0}
    return {
        "provider_name": config.CHAIN_PROVIDER,
        "is_demo_provider": config.CHAIN_PROVIDER == "demo",
        "watchlist_stats": stats,
    }


@bp.get("/")
def home():
    return render_template("home.html")


@bp.get("/scan")
def scan_page():
    return render_template("scan.html")


@bp.get("/services")
def services():
    return render_template("services.html")


@bp.get("/about")
def about():
    return render_template("about.html")


@bp.get("/contact")
def contact():
    return render_template("contact.html")


# The original shipped these paths; keep them working rather than 404ing
# anyone's existing links.
@bp.get("/scanwallet")
@bp.get("/graphwallet")
def legacy_scan_aliases():
    return render_template("scan.html")
