"""The asset table (``/``), the add and edit form, and delete."""

from __future__ import annotations

from math import ceil
from typing import Any

from flask import abort, flash, redirect, render_template, request, url_for
from pydantic import PositiveInt, ValidationError
from werkzeug.datastructures import MultiDict
from werkzeug.wrappers import Response

from assetapp.brands import ranked_brands
from assetapp.db import get_session
from assetapp.errors import AppError, NotFoundError, VersionConflictError
from assetapp.schemas import AssetCreate, AssetListQuery, AssetOut, AssetUpdate, ListItemOut
from assetapp.services import assets as service
from assetapp.services import lists
from assetapp.services.lists import LISTS
from assetapp.web import (
    FORM,
    FormErrors,
    app_errors,
    bp,
    list_params,
    list_query,
    list_url,
    validation_errors,
)

type Page = str | Response | tuple[str, int]


class AssetEditForm(AssetCreate):
    """The edit page sends every field, so each is required, as on the add page."""

    version: PositiveInt


# ----------------------------------------------------------------- the table


def _sort_url(query: AssetListQuery, column: str) -> str:
    """A header link cycles A to Z, Z to A, then back to ID order."""
    if query.sort != column:
        return list_url(query, sort=column, order="asc", page=1)
    if query.order == "asc":
        return list_url(query, sort=column, order="desc", page=1)
    return list_url(query, sort="id", order="asc", page=1)


@bp.get("/")
def list_assets() -> Page:
    query = list_query(request.args)
    items, total = service.list_assets(get_session(), query)
    pages = max(1, ceil(total / query.page_size))
    if query.page > pages:
        return redirect(list_url(query, page=pages))
    first = (query.page - 1) * query.page_size + 1
    return render_template(
        "assets/list.html",
        assets=[AssetOut.model_validate(a) for a in items],
        query=query,
        total=total,
        pages=pages,
        first=first,
        last=first + len(items) - 1,
        return_fields=list_params(query),
        list_url=lambda **changes: list_url(query, **changes),
        sort_url=lambda column: _sort_url(query, column),
    )


# ------------------------------------------------------------------- the form


def _form_data(form: MultiDict[str, str], *, with_version: bool) -> dict[str, Any]:
    """The posted form as input for AssetCreate / AssetEditForm.

    An empty ``<select>`` (or hidden field) counts as not sent, so it reads as
    "This field is required." rather than "not a valid integer".
    """
    data: dict[str, Any] = {
        "serial_number": form.get("serial_number", ""),
        "brand": form.get("brand", ""),
        "description": form.get("description", ""),
    }
    for field in ("category_id", "version") if with_version else ("category_id",):
        if form.get(field):
            data[field] = form[field]
    if holder := form.get("holder"):
        holder_type, _, holder_id = holder.partition(":")  # "location:2"
        data["holder"] = {"type": holder_type, "id": holder_id}
    return data


def _render_form(
    *,
    values: dict[str, Any],
    errors: FormErrors | None = None,
    asset_id: int | None = None,
    conflict: bool = False,
    status: int = 200,
) -> tuple[str, int]:
    session = get_session()

    def choices(slug: str) -> list[ListItemOut]:
        return [ListItemOut.model_validate(i) for i in lists.list_items(session, LISTS[slug])]

    page = render_template(
        "assets/form.html",
        values=values,
        errors=errors or {},
        asset_id=asset_id,
        conflict=conflict,
        categories=choices("categories"),
        locations=choices("locations"),
        employees=choices("employees"),
        brands=ranked_brands(service.brand_usage(session)),
    )
    return page, status


def _handle_error(
    exc: ValidationError | AppError, values: dict[str, Any], asset_id: int | None
) -> tuple[str, int]:
    if isinstance(exc, ValidationError):
        return _render_form(
            values=values, errors=validation_errors(exc), asset_id=asset_id, status=422
        )
    if isinstance(exc, VersionConflictError):
        errors = {FORM: ["Someone else changed this asset after you opened it."]}
        return _render_form(
            values=values, errors=errors, asset_id=asset_id, conflict=True, status=409
        )
    return _render_form(
        values=values, errors=app_errors(exc), asset_id=asset_id, status=exc.status_code
    )


@bp.route("/assets/new", methods=["GET", "POST"])
def new_asset() -> Page:
    if request.method == "GET":
        return _render_form(values={})
    values = request.form.to_dict()
    try:
        data = AssetCreate.model_validate(_form_data(request.form, with_version=False))
        asset = service.create_asset(get_session(), data)
    except (ValidationError, AppError) as exc:
        return _handle_error(exc, values, asset_id=None)
    flash(f"Asset {asset.serial_number} added.", "success")
    return redirect(url_for("web.list_assets"))


@bp.route("/assets/<int:asset_id>/edit", methods=["GET", "POST"])
def edit_asset(asset_id: int) -> Page:
    session = get_session()
    if request.method == "GET":
        try:
            asset = AssetOut.model_validate(service.get_asset(session, asset_id))
        except NotFoundError:
            abort(404)
        values = {
            "serial_number": asset.serial_number,
            "category_id": str(asset.category_id),
            "brand": asset.brand,
            "holder": f"{asset.holder.type}:{asset.holder.id}" if asset.holder else "",
            "description": asset.description or "",
            "version": str(asset.version),
        }
        return _render_form(values=values, asset_id=asset_id)

    values = request.form.to_dict()
    try:
        form = AssetEditForm.model_validate(_form_data(request.form, with_version=True))
        updated = service.update_asset(
            session, asset_id, AssetUpdate.model_validate(form.model_dump())
        )
    except NotFoundError as exc:
        flash(exc.message, "error")
        return redirect(url_for("web.list_assets"))
    except (ValidationError, AppError) as exc:
        return _handle_error(exc, values, asset_id=asset_id)
    flash(f"Asset {updated.serial_number} saved.", "success")
    return redirect(url_for("web.list_assets"))


# --------------------------------------------------------------------- delete


@bp.post("/assets/<int:asset_id>/delete")
def delete_asset(asset_id: int) -> Response:
    """Deletes, then goes back to the table, on the same page and sort."""
    back = redirect(list_url(list_query(request.form)))
    session = get_session()
    try:
        version = int(request.form.get("version", ""))
    except ValueError:
        flash("The delete form had no valid version. Reload the page and try again.", "error")
        return back
    try:
        serial_number = service.get_asset(session, asset_id).serial_number
        service.delete_asset(session, asset_id, version)
    except AppError as exc:
        flash(exc.message, "error")
    else:
        flash(f"Asset {serial_number} deleted.", "success")
    return back
