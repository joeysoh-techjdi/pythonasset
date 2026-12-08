"""``/admin/<list>``: categories, employees and locations.

One set of views serves all three lists, driven by the ``LISTS`` registry.
"""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for
from pydantic import ValidationError
from werkzeug.wrappers import Response

from assetapp.db import get_session
from assetapp.errors import AppError, NotFoundError
from assetapp.schemas import ListItemOut
from assetapp.services import lists
from assetapp.services.lists import LISTS, ListSpec
from assetapp.web import FormErrors, app_errors, bp, validation_errors

type Page = str | Response | tuple[str, int]


def _spec(list_name: str) -> ListSpec:
    spec = LISTS.get(list_name)
    if spec is None:
        abort(404)
    return spec


def _back(spec: ListSpec) -> Response:
    return redirect(url_for("web.admin_list", list_name=spec.slug))


@bp.get("/admin/")
def admin_home() -> Response:
    return redirect(url_for("web.admin_list", list_name="categories"))


@bp.route("/admin/<list_name>", methods=["GET", "POST"])
def admin_list(list_name: str) -> Page:
    """The list's table, with an inline "Add" form that posts here."""
    spec = _spec(list_name)
    session = get_session()
    values = {"name": ""}
    errors: FormErrors = {}
    status = 200
    if request.method == "POST":
        values = {"name": request.form.get("name", "")}
        try:
            data = spec.schema.model_validate(values)
            item = lists.create_item(session, spec, data.name)
        except ValidationError as exc:
            errors, status = validation_errors(exc), 422
        except AppError as exc:
            errors, status = app_errors(exc), exc.status_code
        else:
            flash(f"{spec.label} '{item.name}' added.", "success")
            return _back(spec)
    items = [ListItemOut.model_validate(i) for i in lists.list_items(session, spec)]
    page = render_template(
        "admin/list.html", spec=spec, lists=LISTS, items=items, values=values, errors=errors
    )
    return page, status


@bp.route("/admin/<list_name>/<int:item_id>/edit", methods=["GET", "POST"])
def admin_rename(list_name: str, item_id: int) -> Page:
    spec = _spec(list_name)
    session = get_session()
    try:
        item = ListItemOut.model_validate(lists.get_item(session, spec, item_id))
    except NotFoundError:
        abort(404)
    values = {"name": item.name}
    errors: FormErrors = {}
    status = 200
    if request.method == "POST":
        values = {"name": request.form.get("name", "")}
        try:
            data = spec.schema.model_validate(values)
            renamed = lists.rename_item(session, spec, item_id, data.name)
        except NotFoundError as exc:
            flash(exc.message, "error")
            return _back(spec)
        except ValidationError as exc:
            errors, status = validation_errors(exc), 422
        except AppError as exc:
            errors, status = app_errors(exc), exc.status_code
        else:
            flash(f"{spec.label} '{item.name}' renamed to '{renamed.name}'.", "success")
            return _back(spec)
    page = render_template(
        "admin/form.html", spec=spec, lists=LISTS, item=item, values=values, errors=errors
    )
    return page, status


@bp.post("/admin/<list_name>/<int:item_id>/delete")
def admin_delete(list_name: str, item_id: int) -> Response:
    spec = _spec(list_name)
    session = get_session()
    try:
        name = lists.get_item(session, spec, item_id).name
        lists.delete_item(session, spec, item_id)
    except AppError as exc:
        flash(exc.message, "error")
    else:
        flash(f"{spec.label} '{name}' deleted.", "success")
    return _back(spec)
