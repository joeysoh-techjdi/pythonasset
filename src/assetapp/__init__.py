"""Asset management: a Flask app for tracking company assets.

Run it with ``flask --app assetapp run --debug``. See README.md.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from flask import Flask
from flask_wtf.csrf import CSRFProtect

csrf = CSRFProtect()


def create_app(test_config: Mapping[str, Any] | None = None) -> Flask:
    """The application factory."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY="dev",  # only for development: set FLASK_SECRET_KEY or instance/config.py
        DATABASE=os.path.join(app.instance_path, "assets.sqlite"),
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    if test_config is None:
        app.config.from_pyfile("config.py", silent=True)
        app.config.from_prefixed_env()
    else:
        app.config.from_mapping(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    app.json.sort_keys = False  # type: ignore[attr-defined]  # keep the output models' key order

    from assetapp import api, db, seed, web

    db.init_app(app)
    csrf.init_app(app)
    csrf.exempt(api.bp)  # a JSON request cannot be sent cross-site without CORS
    app.register_blueprint(api.bp)
    app.register_blueprint(web.bp)
    app.cli.add_command(seed.seed_command)
    return app
