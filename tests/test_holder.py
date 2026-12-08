"""The polymorphic holder: an asset is at a location or on loan to an employee."""

from __future__ import annotations

import pytest
from helpers import at, lent_to
from sqlalchemy import text


def test_lend_and_bring_back(client, api):
    hq = api.location("HQ Floor 2")
    daniel = api.employee("Daniel Tan")
    asset = api.asset(holder=at(hq))
    assert asset["holder"] == {"type": "location", "id": hq["id"], "name": "HQ Floor 2"}

    url = f"/api/assets/{asset['id']}"
    lent = client.patch(url, json={"holder": lent_to(daniel), "version": 1}).json
    assert lent["holder"] == {"type": "employee", "id": daniel["id"], "name": "Daniel Tan"}
    assert lent["version"] == 2

    back = client.patch(url, json={"holder": at(hq), "version": 2}).json
    assert back["holder"] == {"type": "location", "id": hq["id"], "name": "HQ Floor 2"}
    assert back["version"] == 3


def test_holder_is_stored_as_type_and_id(api, session):
    daniel = api.employee("Daniel Tan")
    api.asset(holder=lent_to(daniel))
    row = session.execute(text("SELECT holder_type, holder_id FROM assets")).one()
    assert tuple(row) == ("employee", daniel["id"])


@pytest.fixture
def threes(api):
    """Three locations and three employees: location 3 and employee 3 both exist."""
    locations = [api.location(f"Location {n}") for n in (1, 2, 3)]
    employees = [api.employee(f"Employee {n}") for n in (1, 2, 3)]
    assert locations[2]["id"] == employees[2]["id"] == 3
    return locations[2], employees[2]


def test_same_id_different_type_in_reads(client, api, threes):
    location3, employee3 = threes
    at_location = api.asset("SN-L", holder=at(location3))
    on_loan = api.asset("SN-E", holder=lent_to(employee3))
    assert at_location["holder"]["name"] == "Location 3"
    assert on_loan["holder"]["name"] == "Employee 3"

    items = client.get("/api/assets/").json["items"]
    assert [i["holder"] for i in items] == [
        {"type": "location", "id": 3, "name": "Location 3"},
        {"type": "employee", "id": 3, "name": "Employee 3"},
    ]


def test_same_id_different_type_in_delete_guard(client, api, threes):
    location3, _employee3 = threes
    api.asset(holder=at(location3))
    assert client.delete("/api/employees/3").status_code == 204  # employee 3 holds nothing
    response = client.delete("/api/locations/3")
    assert response.status_code == 409
    assert response.json["code"] == "in_use"


def test_renaming_a_holder_changes_holder_name(client, api):
    hq = api.location("HQ")
    asset = api.asset(holder=at(hq))
    client.patch(f"/api/locations/{hq['id']}", json={"name": "Head Office"})
    holder = client.get(f"/api/assets/{asset['id']}").json["holder"]
    assert holder["name"] == "Head Office"


@pytest.mark.parametrize(
    ("holder", "loc"),
    [
        ({"type": "vendor", "id": 1}, ["holder", "type"]),
        ({"type": "employee"}, ["holder", "id"]),
        ({"type": "location", "id": 0}, ["holder", "id"]),
        ({"type": "location", "id": 1, "name": "x"}, ["holder", "name"]),
        ("location:1", ["holder"]),
    ],
)
def test_invalid_holder_is_422(client, holder, loc):
    body = {"serial_number": "SN-1", "category_id": 1, "brand": "Acme", "holder": holder}
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 422
    assert response.json["code"] == "validation_error"
    assert loc in [e["loc"] for e in response.json["errors"]]


def test_missing_holder_is_422(client):
    body = {"serial_number": "SN-1", "category_id": 1, "brand": "Acme"}
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 422
    assert ["holder"] in [e["loc"] for e in response.json["errors"]]


@pytest.mark.parametrize(
    ("holder", "message"),
    [
        ({"type": "employee", "id": 99}, "Employee 99 does not exist"),
        ({"type": "location", "id": 99}, "Location 99 does not exist"),
    ],
)
def test_unknown_holder_is_invalid_reference(client, holder, message):
    body = {"serial_number": "SN-1", "category_id": 1, "brand": "Acme", "holder": holder}
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 422
    assert response.json == {"code": "invalid_reference", "message": message, "field": "holder"}


def test_deleted_holder_is_invalid_reference(client, api):
    pat = api.employee("Pat Lee")
    client.delete(f"/api/employees/{pat['id']}")
    body = {"serial_number": "SN-1", "category_id": 1, "brand": "Acme", "holder": lent_to(pat)}
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 422
    assert response.json["message"] == "Employee 'Pat Lee' has been deleted"

    asset = api.asset()
    url = f"/api/assets/{asset['id']}"
    response = client.patch(url, json={"holder": lent_to(pat), "version": 1})
    assert response.status_code == 422
    assert response.json["message"] == "Employee 'Pat Lee' has been deleted"
    assert client.get(url).json["version"] == 1


def test_employee_names_need_not_be_unique(api):
    first = api.employee("Pat Lee")
    second = api.employee("Pat Lee")
    assert first["id"] != second["id"]
