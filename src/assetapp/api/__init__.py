"""The JSON API under ``/api``, and its error responses.

Every error body is ``{"code": ..., "message": ...}``, plus details:
``current_version`` for a version conflict, ``errors`` for invalid input.
"""

from __future__ import annotations

import json
import re

from flask import Blueprint, Response, jsonify, request
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Response as WerkzeugResponse

from assetapp.errors import AppError

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.errorhandler(AppError)
def handle_app_error(exc: AppError) -> tuple[Response, int]:
    return jsonify(code=exc.code, message=exc.message, **exc.details), exc.status_code


@bp.errorhandler(ValidationError)
def handle_validation_error(exc: ValidationError) -> tuple[Response, int]:
    # exc.json() turns the exceptions some errors carry in "ctx" into text.
    errors = json.loads(exc.json(include_url=False))
    return jsonify(code="validation_error", message="Invalid request", errors=errors), 422


def _snake_case(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


@bp.app_errorhandler(HTTPException)
def handle_http_error(exc: HTTPException) -> HTTPException | WerkzeugResponse:
    """JSON for Werkzeug's errors under /api (bad JSON, 404, 405, 413, 415).

    An app-wide handler, because a URL that matches no route never reaches the
    blueprint. Pages outside /api keep Flask's HTML error pages.
    """
    if request.path != "/api" and not request.path.startswith("/api/"):
        return exc
    response = exc.get_response()  # keeps headers such as Allow
    response.content_type = "application/json"
    response.data = json.dumps({"code": _snake_case(exc.name), "message": exc.description}).encode()
    return response


from assetapp.api import assets, lists  # noqa: E402, F401  (registers the routes)
