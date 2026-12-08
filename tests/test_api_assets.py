"""``/api/assets``: CRUD, validation, optimistic locking, sorting and pages."""

from __future__ import annotations

import re

import pytest
from helpers import at

ISO_UTC = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


# ----------------------------------------------------------------------- CRUD


def test_create_and_get(client, api):
    store = api.store()
    body = {
        "serial_number": " SN-1 ",
        "category_id": 2,
        "brand": " Acme ",
        "description": "  27-inch  ",
        "holder": at(store),
    }
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 201
    asset = response.json
    assert response.headers["Location"] == f"/api/assets/{asset['id']}"
    assert asset == {
        "id": 1,
        "serial_number": "SN-1",
        "category_id": 2,
        "category": {"id": 2, "name": "Desktop"},
        "brand": "Acme",
        "description": "27-inch",
        "holder": {"type": "location", "id": store["id"], "name": "Store"},
        "version": 1,
        "created_at": asset["created_at"],
        "updated_at": asset["created_at"],
    }
    assert ISO_UTC.match(asset["created_at"])
    assert list(asset) == [  # the output model's order
        "id",
        "serial_number",
        "category_id",
        "category",
        "brand",
        "description",
        "holder",
        "version",
        "created_at",
        "updated_at",
    ]
    assert client.get("/api/assets/1").json == asset


def test_get_missing_asset(client):
    response = client.get("/api/assets/9")
    assert response.status_code == 404
    assert response.json == {"code": "not_found", "message": "Asset 9 not found"}
    assert client.get("/api/assets/x").status_code == 404


def test_update_bumps_version(client, api):
    asset = api.asset()
    response = client.patch("/api/assets/1", json={"brand": "HP", "category_id": 3, "version": 1})
    assert response.status_code == 200
    updated = response.json
    assert updated["brand"] == "HP"
    assert updated["category"] == {"id": 3, "name": "Monitor"}
    assert updated["version"] == 2
    assert updated["serial_number"] == asset["serial_number"]  # not sent, not changed
    assert updated["created_at"] == asset["created_at"]


def test_delete(client, api):
    api.asset()
    response = client.delete("/api/assets/1?version=1")
    assert response.status_code == 204
    assert client.get("/api/assets/1").status_code == 404


@pytest.mark.parametrize("query", ["", "?version=", "?version=x", "?version=0"])
def test_delete_needs_a_version(client, api, query):
    api.asset()
    response = client.delete(f"/api/assets/1{query}")
    assert response.status_code == 422
    assert response.json["code"] == "validation_error"
    assert response.json["errors"][0]["loc"] == ["version"]
    assert client.get("/api/assets/1").status_code == 200


def test_delete_missing_asset(client):
    response = client.delete("/api/assets/9?version=1")
    assert response.status_code == 404


# ---------------------------------------------------------- optimistic locking


def test_stale_patch_is_refused(client, api):
    api.asset()
    client.patch("/api/assets/1", json={"brand": "HP", "version": 1})
    response = client.patch("/api/assets/1", json={"brand": "Dell", "version": 1})
    assert response.status_code == 409
    assert response.json == {
        "code": "version_conflict",
        "message": "Asset 1 has changed since you loaded it "
        "(you sent version 1; it is now at version 2).",
        "current_version": 2,
    }
    current = client.get("/api/assets/1").json
    assert current["brand"] == "HP"
    assert current["version"] == 2


def test_stale_delete_is_refused(client, api):
    api.asset()
    client.patch("/api/assets/1", json={"brand": "HP", "version": 1})
    response = client.delete("/api/assets/1?version=1")
    assert response.status_code == 409
    assert response.json["current_version"] == 2
    assert client.get("/api/assets/1").status_code == 200
    assert client.delete("/api/assets/1?version=2").status_code == 204


def test_empty_patch_returns_the_asset(client, api):
    asset = api.asset()
    response = client.patch("/api/assets/1", json={"version": 1})
    assert response.status_code == 200
    assert response.json == asset  # nothing changed, version not bumped


def test_empty_patch_with_stale_version_is_refused(client, api):
    api.asset()
    client.patch("/api/assets/1", json={"brand": "HP", "version": 1})
    response = client.patch("/api/assets/1", json={"version": 1})
    assert response.status_code == 409
    assert response.json["current_version"] == 2


def test_patch_missing_asset(client):
    response = client.patch("/api/assets/9", json={"version": 1})
    assert response.status_code == 404
    response = client.patch("/api/assets/9", json={"brand": "HP", "version": 1})
    assert response.status_code == 404


# ----------------------------------------------------------------- validation


def _body(**fields):
    body = {"serial_number": "SN-1", "category_id": 1, "brand": "Acme"}
    body["holder"] = {"type": "location", "id": 1}
    return body | fields


@pytest.mark.parametrize(
    ("fields", "loc", "error_type"),
    [
        ({"serial_number": ""}, ["serial_number"], "string_too_short"),
        ({"serial_number": "   "}, ["serial_number"], "string_too_short"),
        ({"serial_number": "x" * 101}, ["serial_number"], "string_too_long"),
        ({"brand": " \t "}, ["brand"], "string_too_short"),
        ({"category_id": 0}, ["category_id"], "greater_than"),
        ({"category_id": "abc"}, ["category_id"], "int_parsing"),
        ({"description": "x" * 501}, ["description"], "string_too_long"),
        ({"serialNumber": "SN-2"}, ["serialNumber"], "extra_forbidden"),
        ({"version": 1}, ["version"], "extra_forbidden"),
    ],
)
def test_invalid_create(client, api, fields, loc, error_type):
    api.store()
    response = client.post("/api/assets/", json=_body(**fields))
    assert response.status_code == 422
    assert {"loc": loc, "type": error_type} in [
        {"loc": e["loc"], "type": e["type"]} for e in response.json["errors"]
    ]


def test_lengths_count_trimmed_text(client, api):
    api.store()
    body = _body(serial_number=f"  {'x' * 100}  ", description=f" {'d' * 500} ")
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 201
    assert response.json["serial_number"] == "x" * 100


@pytest.mark.parametrize("description", ["", "   ", None])
def test_blank_description_becomes_null(client, api, description):
    api.store()
    response = client.post("/api/assets/", json=_body(description=description))
    assert response.status_code == 201
    assert response.json["description"] is None


def test_numbers_in_strings_are_accepted(client, api):
    api.store()
    body = _body(category_id="2", holder={"type": "location", "id": "1"})
    response = client.post("/api/assets/", json=body)
    assert response.status_code == 201
    assert response.json["category_id"] == 2


@pytest.mark.parametrize("field", ["serial_number", "category_id", "brand", "holder"])
def test_null_for_a_required_field_on_patch(client, api, field):
    api.asset()
    response = client.patch("/api/assets/1", json={field: None, "version": 1})
    assert response.status_code == 422
    assert response.json["errors"][0]["msg"] == f"Value error, {field} cannot be null"
    assert client.get("/api/assets/1").json["version"] == 1


def test_null_description_on_patch_clears_it(client, api):
    api.asset(description="Old")
    response = client.patch("/api/assets/1", json={"description": None, "version": 1})
    assert response.status_code == 200
    assert response.json["description"] is None
    assert response.json["version"] == 2


@pytest.mark.parametrize(
    "body",
    [{"brand": "HP"}, {"brand": "HP", "version": 0}, {"brand": "HP", "version": 1, "id": 5}],
)
def test_invalid_patch(client, api, body):
    api.asset()
    response = client.patch("/api/assets/1", json=body)
    assert response.status_code == 422


def test_duplicate_serial_number_on_patch(client, api):
    api.asset("SN-1")
    api.asset("SN-2")
    response = client.patch("/api/assets/2", json={"serial_number": "sn-1", "version": 1})
    assert response.status_code == 409
    assert response.json["code"] == "duplicate"
    assert response.json["field"] == "serial_number"


def test_asset_may_change_the_case_of_its_own_serial_number(client, api):
    api.asset("sn-1")
    response = client.patch("/api/assets/1", json={"serial_number": "SN-1", "version": 1})
    assert response.status_code == 200
    assert response.json["serial_number"] == "SN-1"


@pytest.mark.parametrize(
    ("category_id", "message"),
    [(9, "Category 9 does not exist"), (5, "Category 'Printer' has been deleted")],
)
def test_bad_category_is_invalid_reference(client, api, category_id, message):
    client.delete("/api/categories/5")
    api.store()
    response = client.post("/api/assets/", json=_body(category_id=category_id))
    assert response.status_code == 422
    assert response.json == {
        "code": "invalid_reference",
        "message": message,
        "field": "category_id",
    }

    api.asset()
    response = client.patch("/api/assets/1", json={"category_id": category_id, "version": 1})
    assert response.status_code == 422
    assert response.json["message"] == message


# -------------------------------------------------------- HTTP-level errors


def test_malformed_json_is_400(client):
    response = client.post("/api/assets/", data="{bad", content_type="application/json")
    assert response.status_code == 400
    assert response.json["code"] == "bad_request"


def test_body_that_is_not_json_is_415(client):
    response = client.post("/api/assets/", data={"serial_number": "SN-1"})
    assert response.status_code == 415
    assert response.json["code"] == "unsupported_media_type"


def test_wrong_method_is_405_with_allow(client):
    response = client.put("/api/assets/1", json={})
    assert response.status_code == 405
    assert response.json["code"] == "method_not_allowed"
    assert "PATCH" in response.headers["Allow"]


def test_too_large_is_413(client):
    response = client.post("/api/categories/", json={"name": "x" * (2 * 1024 * 1024)})
    assert response.status_code == 413
    assert response.json["code"] == "request_entity_too_large"


def test_unknown_api_url_is_json_404(client):
    response = client.get("/api/nothing")
    assert response.status_code == 404
    assert response.content_type == "application/json"
    assert response.json["code"] == "not_found"


# ------------------------------------------------------------ list and pages


def _make(api, rows):
    """rows: (serial, brand, category_id)."""
    for serial, brand, category_id in rows:
        api.asset(serial, brand=brand, category_id=category_id)


def _ids(client, query):
    response = client.get(f"/api/assets/?{query}")
    assert response.status_code == 200, response.json
    return [a["id"] for a in response.json["items"]]


@pytest.fixture
def sortable(api, client):
    client.post("/api/categories/", json={"name": "camera"})  # id 6, lower case
    _make(
        api,
        [
            ("SN-1", "dell", 1),  # Laptop
            ("SN-2", "Apple", 3),  # Monitor
            ("SN-3", "Dell", 6),  # camera
            ("SN-4", "apple", 2),  # Desktop
            ("SN-5", "Cisco", 1),  # Laptop
        ],
    )


def test_sort_by_id(client, sortable):
    assert _ids(client, "") == [1, 2, 3, 4, 5]
    assert _ids(client, "sort=id&order=desc") == [5, 4, 3, 2, 1]


def test_sort_by_brand_ignores_case_with_ties_in_id_order(client, sortable):
    assert _ids(client, "sort=brand") == [2, 4, 5, 1, 3]
    assert _ids(client, "sort=brand&order=desc") == [1, 3, 5, 2, 4]


def test_sort_by_category_ignores_case_with_ties_in_id_order(client, sortable):
    # camera, Desktop, Laptop, Laptop, Monitor
    assert _ids(client, "sort=category") == [3, 4, 1, 5, 2]
    assert _ids(client, "sort=category&order=desc") == [2, 1, 5, 4, 3]


def test_pages(client, api):
    _make(api, [(f"SN-{n}", "Acme", 1) for n in range(1, 6)])
    page = client.get("/api/assets/?page_size=2").json
    assert [a["id"] for a in page["items"]] == [1, 2]
    assert (page["total"], page["page"], page["page_size"]) == (5, 1, 2)
    assert _ids(client, "page_size=2&page=3") == [5]  # a short last page
    past_the_end = client.get("/api/assets/?page_size=2&page=4").json
    assert past_the_end == {"items": [], "total": 5, "page": 4, "page_size": 2}


def test_pages_do_not_overlap_with_ties(client, api):
    _make(api, [(f"SN-{n}", "Same", 1) for n in range(1, 8)])
    seen = []
    for page in (1, 2, 3):
        seen += _ids(client, f"sort=brand&order=desc&page_size=3&page={page}")
    assert seen == [1, 2, 3, 4, 5, 6, 7]


def test_default_page_size_is_20(client):
    assert client.get("/api/assets/").json == {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 20,
    }


@pytest.mark.parametrize(
    "query",
    [
        "sort=serial_number",
        "order=up",
        "page=0",
        "page=x",
        "page_size=0",
        "page_size=101",
        "pageSize=10",
    ],
)
def test_bad_list_query_is_422(client, query):
    response = client.get(f"/api/assets/?{query}")
    assert response.status_code == 422
    assert response.json["code"] == "validation_error"
