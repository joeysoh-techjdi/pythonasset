"""Guarded writes: the check is in the same statement as the write.

The race tests put a competing delete, on another connection, exactly between
"the request arrives" and "the write runs" (``run_before``). An
implementation that checks first and writes after would let the delete land
in between and save a row that points at a deleted category or holder;
``test_harness_catches_check_then_write`` shows that it does.
"""

from __future__ import annotations

import re

import pytest
from helpers import at, lent_to
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from assetapp.db import get_engine
from assetapp.models import Asset, Category, HolderType, Location

READS_A_LIST = re.compile(r"\bFROM (categories|employees|locations)\b")


def _asset_body(category_id: int = 1, holder: dict | None = None) -> dict:
    holder = holder or {"type": "location", "id": 1}
    return {"serial_number": "SN-1", "category_id": category_id, "brand": "Acme", "holder": holder}


def _writes(sql_log: list[str]) -> list[str]:
    return [s for s in sql_log if s.startswith(("INSERT", "UPDATE", "DELETE"))]


# ------------------------------------------------------------------ SQL shape


def test_create_is_one_guarded_insert(client, api, sql_log):
    location = api.location("HQ")
    sql_log.clear()
    assert client.post("/api/assets/", json=_asset_body(holder=at(location))).status_code == 201

    inserts = [i for i, s in enumerate(sql_log) if s.startswith("INSERT INTO assets")]
    assert len(inserts) == 1
    statement = sql_log[inserts[0]]
    assert "SELECT" in statement
    assert "WHERE (EXISTS (SELECT * \nFROM categories" in statement
    assert "AND (EXISTS (SELECT * \nFROM locations" in statement
    assert statement.endswith("RETURNING id")
    assert not [s for s in sql_log[: inserts[0]] if READS_A_LIST.search(s)]
    assert _writes(sql_log) == [statement]


def test_update_guards_only_what_changes(client, api, sql_log):
    pat = api.employee("Pat Lee")
    asset = api.asset()
    url = f"/api/assets/{asset['id']}"

    def update_sql(body: dict) -> str:
        sql_log.clear()
        response = client.patch(url, json=body)
        assert response.status_code == 200, response.json
        writes = _writes(sql_log)
        assert len(writes) == 1
        before = sql_log[: sql_log.index(writes[0])]
        assert before == []  # nothing is read before the write
        return writes[0]

    brand_only = update_sql({"brand": "HP", "version": 1})
    assert brand_only.startswith("UPDATE assets SET brand=?")
    assert "assets.version = ?" in brand_only
    assert "EXISTS" not in brand_only

    category = update_sql({"category_id": 2, "version": 2})
    assert "EXISTS (SELECT * \nFROM categories" in category
    assert "employees" not in category
    assert "locations" not in category

    holder = update_sql({"holder": lent_to(pat), "version": 3})
    assert "EXISTS (SELECT * \nFROM employees" in holder
    assert "categories" not in holder


@pytest.mark.parametrize(
    ("list_name", "guard"),
    [
        ("categories", "WHERE categories.id = assets.category_id AND assets.deleted_at IS NULL"),
        (
            "employees",
            "WHERE assets.holder_type = ? AND assets.holder_id = employees.id "
            "AND assets.deleted_at IS NULL",
        ),
        (
            "locations",
            "WHERE assets.holder_type = ? AND assets.holder_id = locations.id "
            "AND assets.deleted_at IS NULL",
        ),
    ],
)
def test_list_delete_is_one_guarded_update(client, sql_log, list_name, guard):
    item = client.post(f"/api/{list_name}/", json={"name": "Spare"}).json
    sql_log.clear()
    assert client.delete(f"/api/{list_name}/{item['id']}").status_code == 204
    writes = _writes(sql_log)
    assert len(writes) == 1
    assert writes[0].startswith(f"UPDATE {list_name} SET deleted_at=CURRENT_TIMESTAMP WHERE ")
    assert "NOT (EXISTS (SELECT 1 \nFROM assets" in writes[0]
    assert guard in writes[0]
    assert len(sql_log) == 1  # nothing read before it


def test_asset_delete_is_one_guarded_update(client, api, sql_log):
    asset = api.asset()
    sql_log.clear()
    assert client.delete(f"/api/assets/{asset['id']}?version=1").status_code == 204
    assert sql_log == [
        "UPDATE assets SET version=(assets.version + ?), deleted_at=CURRENT_TIMESTAMP "
        "WHERE assets.id = ? AND assets.version = ? AND assets.deleted_at IS NULL"
    ]


# ---------------------------------------------------------------------- races


@pytest.mark.parametrize(
    ("list_name", "message"),
    [
        ("categories", "Category 'Tablet' has been deleted"),
        ("employees", "Employee 'Pat Lee' has been deleted"),
        ("locations", "Location 'HQ' has been deleted"),
    ],
)
def test_reference_deleted_just_before_insert(
    client, api, session, run_before, delete_elsewhere, list_name, message
):
    category = api.category("Tablet")
    location = api.location("HQ")
    employee = api.employee("Pat Lee")
    target = {"categories": category, "employees": employee, "locations": location}[list_name]
    holder = lent_to(employee) if list_name == "employees" else at(location)

    with run_before("INSERT INTO assets", delete_elsewhere(list_name, target["id"])):
        response = client.post("/api/assets/", json=_asset_body(category["id"], holder))

    assert response.status_code == 422
    assert response.json["code"] == "invalid_reference"
    assert response.json["message"] == message
    assert session.scalars(select(Asset)).all() == []


@pytest.mark.parametrize("what", ["category", "employee", "location"])
def test_reference_deleted_just_before_update(
    client, api, session, run_before, delete_elsewhere, what
):
    asset = api.asset()
    new = {
        "category": lambda: ("categories", api.category("Tablet"), "category_id"),
        "employee": lambda: ("employees", api.employee("Pat Lee"), "holder"),
        "location": lambda: ("locations", api.location("Annex"), "holder"),
    }
    list_name, item, field = new[what]()
    value = {
        "category_id": item["id"],
        "holder": {"type": what, "id": item["id"]},
    }[field]

    with run_before("UPDATE assets", delete_elsewhere(list_name, item["id"])):
        response = client.patch(
            f"/api/assets/{asset['id']}", json={field: value, "brand": "Changed", "version": 1}
        )

    assert response.status_code == 422
    assert response.json["code"] == "invalid_reference"
    assert response.json["message"] == f"{what.title()} '{item['name']}' has been deleted"
    row = session.execute(text("SELECT brand, version, category_id, holder_id FROM assets")).one()
    assert tuple(row) == ("Acme", 1, 1, api.store()["id"])  # unchanged


def test_harness_catches_check_then_write(app, api, session, run_before, delete_elsewhere):
    """A check-then-write create, under the same harness, saves a broken row.

    This is why the race tests above mean something: they would fail against
    such an implementation.
    """
    category = api.category("Tablet")
    location = api.location("HQ")

    def check_then_write(other: Session) -> None:
        assert other.scalar(
            select(Category).where(Category.id == category["id"], Category.active())
        )
        assert other.scalar(
            select(Location).where(Location.id == location["id"], Location.active())
        )
        other.execute(
            insert(Asset).values(
                serial_number="SN-1",
                category_id=category["id"],
                brand="Acme",
                holder_type=HolderType.LOCATION,
                holder_id=location["id"],
            )
        )
        other.commit()

    with (
        run_before("INSERT INTO assets", delete_elsewhere("categories", category["id"])),
        Session(get_engine(app)) as naive,
    ):
        check_then_write(naive)

    row = session.execute(
        text(
            "SELECT categories.deleted_at FROM assets "
            "JOIN categories ON categories.id = assets.category_id"
        )
    ).one()
    assert row.deleted_at is not None  # an active asset in a deleted category


# --------------------------------------------------------------------- in use


@pytest.mark.parametrize(
    ("list_name", "name", "holder_type", "phrase"),
    [
        ("categories", "Tablet", None, "Category 'Tablet' is used by"),
        ("employees", "Daniel Tan", "employee", "Employee 'Daniel Tan' still has"),
        ("locations", "Annex", "location", "Location 'Annex' still has"),
    ],
)
def test_in_use_until_assets_move_or_go(client, api, list_name, name, holder_type, phrase):
    item = client.post(f"/api/{list_name}/", json={"name": name}).json
    if holder_type is None:
        fields = {"category_id": item["id"]}
    else:
        fields = {"holder": {"type": holder_type, "id": item["id"]}}
    first = api.asset("SN-1", **fields)
    url = f"/api/{list_name}/{item['id']}"

    response = client.delete(url)
    assert response.status_code == 409
    assert response.json == {
        "code": "in_use",
        "message": f"{phrase} 1 asset. Move or delete it first.",
        "asset_count": 1,
    }

    second = api.asset("SN-2", **fields)
    response = client.delete(url)
    assert response.json["message"] == f"{phrase} 2 assets. Move or delete them first."

    # Move one away, delete the other: then the item can go.
    away = {"category_id": 1} if holder_type is None else {"holder": at(api.store())}
    client.patch(f"/api/assets/{first['id']}", json=away | {"version": 1})
    client.delete(f"/api/assets/{second['id']}?version=1")
    assert client.delete(url).status_code == 204


def test_deleted_assets_do_not_count_as_in_use(client, api):
    pat = api.employee("Pat Lee")
    asset = api.asset(holder=lent_to(pat))
    client.delete(f"/api/assets/{asset['id']}?version=1")
    assert client.delete(f"/api/employees/{pat['id']}").status_code == 204


def test_unique_index_is_the_duplicate_check(client, api, sql_log):
    """EAFP: no SELECT looks for a duplicate first; the unique index refuses it."""
    api.asset("SN-1")
    sql_log.clear()
    response = client.post("/api/assets/", json=_asset_body() | {"serial_number": "sn-1"})
    assert response.status_code == 409
    assert response.json == {
        "code": "duplicate",
        "message": "Serial number 'sn-1' is already in use",
        "field": "serial_number",
    }
    assert sql_log[0].startswith("INSERT INTO assets")
