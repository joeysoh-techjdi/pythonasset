"""Server-rendered pages, and helpers to parse their forms.

The pages call the same services as the API. Forms follow Post/Redirect/Get
with ``flash()`` messages; on an error they are rendered again, with each
message beside its field and the typed values kept.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Blueprint, url_for
from pydantic import ValidationError
from pydantic_core import ErrorDetails

from assetapp.errors import AppError
from assetapp.schemas import AssetListQuery

bp = Blueprint("web", __name__)

FormErrors = dict[str, list[str]]
FORM = "_form"  # the key for messages that belong to no single field


def _message(error: ErrorDetails) -> str:
    ctx = error.get("ctx", {})
    if error["type"] == "missing" or (
        error["type"] == "string_too_short" and ctx.get("min_length") == 1
    ):
        return "This field is required."
    return error["msg"]


def validation_errors(exc: ValidationError) -> FormErrors:
    """Pydantic's errors, keyed by field (``loc[0]``)."""
    errors: FormErrors = {}
    for error in exc.errors(include_url=False):
        field = str(error["loc"][0]) if error["loc"] else FORM
        errors.setdefault(field, []).append(_message(error))
    return errors


def app_errors(exc: AppError) -> FormErrors:
    """A domain error, beside its field when it names one."""
    return {exc.details.get("field", FORM): [exc.message]}


def list_query(values: Mapping[str, str]) -> AssetListQuery:
    """The asset table's sort and page, from a query string or form.

    Unknown keys are ignored, and invalid values fall back to the defaults.
    """
    keys = AssetListQuery.model_fields
    try:
        return AssetListQuery.model_validate({k: v for k, v in values.items() if k in keys})
    except ValidationError:
        return AssetListQuery()


def list_params(query: AssetListQuery, **changes: Any) -> dict[str, Any]:
    """The query string for the asset table, without the default values."""
    query = query.model_copy(update=changes)
    defaults = AssetListQuery()
    return {k: v for k, v in query.model_dump().items() if v != getattr(defaults, k)}


def list_url(query: AssetListQuery, **changes: Any) -> str:
    return url_for("web.list_assets", **list_params(query, **changes))


from assetapp.web import admin, assets  # noqa: E402, F401  (registers the routes)
