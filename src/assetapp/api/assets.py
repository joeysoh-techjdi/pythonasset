"""``/api/assets``: list with sorting and pages, get, create, update, delete."""

from __future__ import annotations

from typing import Any

from flask import request, url_for

from assetapp.api import bp
from assetapp.db import get_session
from assetapp.schemas import (
    AssetCreate,
    AssetListQuery,
    AssetOut,
    AssetUpdate,
    Page,
    VersionQuery,
)
from assetapp.services import assets as service

type JSON = dict[str, Any]


def _out(asset: object) -> JSON:
    return AssetOut.model_validate(asset).model_dump(mode="json")


@bp.get("/assets/")
def list_assets() -> JSON:
    query = AssetListQuery.model_validate(request.args.to_dict())
    items, total = service.list_assets(get_session(), query)
    page = Page[AssetOut](
        items=[AssetOut.model_validate(a) for a in items],
        total=total,
        page=query.page,
        page_size=query.page_size,
    )
    return page.model_dump(mode="json")


@bp.post("/assets/")
def create_asset() -> tuple[JSON, int, dict[str, str]]:
    data = AssetCreate.model_validate(request.get_json())
    asset = service.create_asset(get_session(), data)
    return _out(asset), 201, {"Location": url_for("api.get_asset", asset_id=asset.id)}


@bp.get("/assets/<int:asset_id>")
def get_asset(asset_id: int) -> JSON:
    return _out(service.get_asset(get_session(), asset_id))


@bp.patch("/assets/<int:asset_id>")
def update_asset(asset_id: int) -> JSON:
    data = AssetUpdate.model_validate(request.get_json())
    return _out(service.update_asset(get_session(), asset_id, data))


@bp.delete("/assets/<int:asset_id>")
def delete_asset(asset_id: int) -> tuple[str, int]:
    query = VersionQuery.model_validate(request.args.to_dict())
    service.delete_asset(get_session(), asset_id, query.version)
    return "", 204
