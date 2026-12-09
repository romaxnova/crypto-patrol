"""CryptoPatrol — Ethereum wallet screening against sanctions and risk lists."""

from __future__ import annotations

import logging

from flask import Flask, jsonify, render_template, request

from . import cli
from . import config as config_module
from .extensions import db

__version__ = "2.0.0"


def create_app(config_name: str | None = None) -> Flask:
    """Build the application.

    Args:
        config_name: ``"test"`` selects the in-memory test configuration;
            anything else uses the environment-driven default.
    """
    app = Flask(__name__, template_folder="../templates", static_folder="../static")

    config_class = config_module.resolve(config_name)
    app.config.from_object(config_class)
    # Keep the class itself reachable for code that wants typed attributes
    # rather than dictionary lookups.
    app.config_object = config_class

    logging.basicConfig(
        level=logging.DEBUG if app.debug else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )

    db.init_app(app)

    from .web import api, views

    app.register_blueprint(views.bp)
    app.register_blueprint(api.bp)
    cli.register(app)

    _register_error_handlers(app)
    _register_security_headers(app)

    with app.app_context():
        # SQLite needs the file to exist before the first request; for other
        # engines this is a no-op when the tables are already there.
        try:
            db.create_all()
        except Exception:  # pragma: no cover - a dead DB should not block boot
            app.logger.warning("Could not create tables at startup.", exc_info=True)

    return app


def _wants_json() -> bool:
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(404)
    def not_found(_error):
        if _wants_json():
            return jsonify({"error": "Not found."}), 404
        return render_template("error.html", code=404,
                               message="That page does not exist."), 404

    @app.errorhandler(429)
    def too_many(error):
        if _wants_json():
            return jsonify({"error": "Too many requests."}), 429
        return render_template("error.html", code=429,
                               message="Too many requests — please slow down."), 429

    @app.errorhandler(500)
    @app.errorhandler(Exception)
    def server_error(error):
        # Let Flask handle its own HTTP exceptions (redirects, 405s, …).
        from werkzeug.exceptions import HTTPException

        if isinstance(error, HTTPException):
            return error

        app.logger.exception("Unhandled error at %s", request.path)
        if _wants_json():
            return jsonify({"error": "Internal server error."}), 500
        return render_template("error.html", code=500,
                               message="Something went wrong on our side."), 500


def _register_security_headers(app: Flask) -> None:
    # Scripts come from two pinned CDNs; everything else is same-origin. This
    # would have blunted the old XSS hole even if the markup bug had survived.
    csp = (
        "default-src 'self'; "
        "script-src 'self' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "media-src 'self'; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    @app.after_request
    def apply_headers(response):
        response.headers.setdefault("Content-Security-Policy", csp)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        return response


__all__ = ["create_app", "db", "__version__"]
