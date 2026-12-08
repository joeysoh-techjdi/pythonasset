"""``/api/categories``, ``/api/employees`` and ``/api/locations``.

Flask's ``MethodView`` + ``register_api()`` pattern: two classes serve all
three lists, registered once per entry of the ``LISTS`` registry.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, request, url_for
from flask.views import MethodView

from assetapp.api import bp
from assetapp.db import get_session
from assetapp.schemas import ListItemOut
from assetapp.services import lists
from assetapp.services.lists import LISTS, ListSpec

type JSON = dict[str, Any]


def _out(item: object) -> JSON:
    return ListItemOut.model_validate(item).model_dump(mode="json")


class GroupAPI(MethodView):
    """``/api/<list>/``: list and create."""

    init_every_request = False

    def __init__(self, spec: ListSpec) -> None:
        self.spec = spec

    def get(self) -> list[JSON]:
        return [_out(item) for item in lists.list_items(get_session(), self.spec)]

    def post(self) -> tuple[JSON, int, dict[str, str]]:
        data = self.spec.schema.model_validate(request.get_json())
        item = lists.create_item(get_session(), self.spec, data.name)
        location = url_for(f"api.{self.spec.slug}-item", item_id=item.id)
        return _out(item), 201, {"Location": location}


class ItemAPI(MethodView):
    """``/api/<list>/<id>``: get, rename and delete."""

    init_every_request = False

    def __init__(self, spec: ListSpec) -> None:
        self.spec = spec

    def get(self, item_id: int) -> JSON:
        return _out(lists.get_item(get_session(), self.spec, item_id))

    def patch(self, item_id: int) -> JSON:
        data = self.spec.schema.model_validate(request.get_json())
        return _out(lists.rename_item(get_session(), self.spec, item_id, data.name))

    def delete(self, item_id: int) -> tuple[str, int]:
        lists.delete_item(get_session(), self.spec, item_id)
        return "", 204


def register_api(blueprint: Blueprint, spec: ListSpec) -> None:
    blueprint.add_url_rule(f"/{spec.slug}/", view_func=GroupAPI.as_view(f"{spec.slug}-group", spec))
    blueprint.add_url_rule(
        f"/{spec.slug}/<int:item_id>", view_func=ItemAPI.as_view(f"{spec.slug}-item", spec)
    )


for _spec in LISTS.values():
    register_api(bp, _spec)
