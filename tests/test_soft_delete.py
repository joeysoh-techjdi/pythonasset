"""Soft delete: a deleted row is hidden from every read, but stays in the table."""

from __future__ import annotations

import pytest
from helpers import at
from sqlalchemy import select, text

from assetapp.models import Asset
from assetapp.services import assets as asset_service


@pytest.mark.parametrize("list_name", ["categories", "employees", "locations"])
def test_deleted_list_item_is_hidden_but_kept(client, session, list_name):
    item = client.post(f"/api/{list_name}/", json={"name": "Old"}).json
    url = f"/api/{list_name}/{item['id']}"
    assert client.delete(url).status_code == 204

    assert item not in client.get(f"/api/{list_name}/").json
    assert client.get(url).status_code == 404
    assert client.patch(url, json={"name": "New"}).status_code == 404
    assert client.delete(url).status_code == 404

    deleted_at = session.scalar(
        text(f"SELECT deleted_at FROM {list_name} WHERE id = :id"), {"id": item["id"]}
    )
    assert deleted_at is not None


def test_deleted_asset_is_hidden_but_kept(client, api, session):
    asset = api.asset()
    url = f"/api/assets/{asset['id']}"
    assert client.delete(f"{url}?version=1").status_code == 204

    assert client.get("/api/assets/").json["items"] == []
    assert client.get("/api/assets/").json["total"] == 0
    assert client.get(url).status_code == 404
    response = client.patch(url, json={"brand": "HP", "version": 2})
    assert response.status_code == 404
    assert client.delete(f"{url}?version=2").status_code == 404

    row = session.execute(text("SELECT deleted_at, version FROM assets")).one()
    assert row.deleted_at is not None
    assert row.version == 2  # the delete bumps the version too


def test_deleted_asset_serial_number_can_be_used_again(client, api):
    asset = api.asset("SN-1")
    client.delete(f"/api/assets/{asset['id']}?version=1")
    again = api.asset("sn-1")
    assert again["id"] != asset["id"]


@pytest.mark.parametrize("list_name", ["categories", "locations"])
def test_deleted_name_can_be_used_again(client, list_name):
    item = client.post(f"/api/{list_name}/", json={"name": "Tablet"}).json
    assert client.post(f"/api/{list_name}/", json={"name": "TABLET"}).status_code == 409
    client.delete(f"/api/{list_name}/{item['id']}")
    response = client.post(f"/api/{list_name}/", json={"name": "TABLET"})
    assert response.status_code == 201


def test_deleted_category_is_not_loaded_as_assets_category(api, client, session):
    asset = api.asset()
    # Only a direct write can delete a category that is in use; the app refuses.
    session.execute(text("UPDATE categories SET deleted_at = CURRENT_TIMESTAMP WHERE id = 1"))
    session.commit()

    loaded = session.scalars(select(Asset)).one()
    assert loaded.category_id == 1
    assert loaded.category is None
    assert asset_service.get_asset(session, asset["id"]).category is None
    output = client.get(f"/api/assets/{asset['id']}").json
    assert output["category_id"] == 1
    assert output["category"] is None


def test_deleted_holder_is_still_loaded(api, client, session):
    employee = api.employee("Pat Lee")
    asset = api.asset(holder={"type": "employee", "id": employee["id"]})
    session.execute(text("UPDATE employees SET deleted_at = CURRENT_TIMESTAMP"))
    session.commit()
    holder = client.get(f"/api/assets/{asset['id']}").json["holder"]
    assert holder == {"type": "employee", "id": employee["id"], "name": "Pat Lee"}


def test_no_statement_ever_deletes(client, api, sql_log):
    store = api.store()
    asset = api.asset()
    client.delete(f"/api/assets/{asset['id']}?version=1")
    client.delete(f"/api/locations/{store['id']}")
    client.delete("/api/categories/2")
    api.asset("SN-2", holder=at(api.location("Elsewhere")))
    assert sql_log
    assert not [s for s in sql_log if s.lstrip().upper().startswith("DELETE")]
