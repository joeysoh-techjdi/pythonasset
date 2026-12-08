"""``/api/categories``, ``/api/employees`` and ``/api/locations``."""

from __future__ import annotations

import pytest

LISTS = ["categories", "employees", "locations"]


def test_categories_start_with_the_defaults(client):
    response = client.get("/api/categories/")
    assert response.status_code == 200
    assert response.json == [
        {"id": 2, "name": "Desktop"},
        {"id": 1, "name": "Laptop"},
        {"id": 3, "name": "Monitor"},
        {"id": 4, "name": "Phone"},
        {"id": 5, "name": "Printer"},
    ]


@pytest.mark.parametrize("list_name", ["employees", "locations"])
def test_lists_start_empty(client, list_name):
    assert client.get(f"/api/{list_name}/").json == []


@pytest.mark.parametrize("list_name", LISTS)
def test_crud(client, list_name):
    response = client.post(f"/api/{list_name}/", json={"name": "  Annex  "})
    assert response.status_code == 201
    item = response.json
    assert item == {"id": item["id"], "name": "Annex"}  # trimmed
    url = f"/api/{list_name}/{item['id']}"
    assert response.headers["Location"] == url

    assert client.get(url).json == item
    renamed = client.patch(url, json={"name": "Annex B"})
    assert renamed.status_code == 200
    assert renamed.json == {"id": item["id"], "name": "Annex B"}
    assert client.get(url).json["name"] == "Annex B"

    response = client.delete(url)
    assert response.status_code == 204
    assert response.data == b""
    assert client.get(url).status_code == 404


@pytest.mark.parametrize("list_name", LISTS)
def test_list_is_sorted_by_name_ignoring_case(client, list_name):
    for name in ("bravo", "Charlie", "alpha"):
        client.post(f"/api/{list_name}/", json={"name": name})
    names = [i["name"] for i in client.get(f"/api/{list_name}/").json]
    assert {"alpha", "bravo", "Charlie"} <= set(names)
    assert names == sorted(names, key=str.casefold)


@pytest.mark.parametrize("list_name", LISTS)
def test_not_found(client, list_name):
    url = f"/api/{list_name}/99"
    label = {"categories": "Category", "employees": "Employee", "locations": "Location"}
    for response in (
        client.get(url),
        client.patch(url, json={"name": "X"}),
        client.delete(url),
    ):
        assert response.status_code == 404
        assert response.json == {"code": "not_found", "message": f"{label[list_name]} 99 not found"}


@pytest.mark.parametrize("list_name", LISTS)
def test_id_that_is_not_a_number_is_404(client, list_name):
    response = client.get(f"/api/{list_name}/abc")
    assert response.status_code == 404
    assert response.json["code"] == "not_found"


@pytest.mark.parametrize(
    ("list_name", "label"), [("categories", "Category"), ("locations", "Location")]
)
def test_duplicate_name_ignoring_case(client, list_name, label):
    client.post(f"/api/{list_name}/", json={"name": "Annex"})
    response = client.post(f"/api/{list_name}/", json={"name": "ANNEX"})
    assert response.status_code == 409
    assert response.json == {
        "code": "duplicate",
        "message": f"{label} 'ANNEX' already exists",
        "field": "name",
    }


@pytest.mark.parametrize("list_name", ["categories", "locations"])
def test_rename_to_a_duplicate(client, list_name):
    client.post(f"/api/{list_name}/", json={"name": "Annex"})
    other = client.post(f"/api/{list_name}/", json={"name": "Basement"}).json
    response = client.patch(f"/api/{list_name}/{other['id']}", json={"name": "annex"})
    assert response.status_code == 409
    assert response.json["code"] == "duplicate"
    assert client.get(f"/api/{list_name}/{other['id']}").json["name"] == "Basement"


@pytest.mark.parametrize("list_name", ["categories", "locations"])
def test_a_row_may_change_the_case_of_its_own_name(client, list_name):
    item = client.post(f"/api/{list_name}/", json={"name": "annex"}).json
    response = client.patch(f"/api/{list_name}/{item['id']}", json={"name": "Annex"})
    assert response.status_code == 200
    assert response.json["name"] == "Annex"


@pytest.mark.parametrize(
    ("list_name", "max_length"), [("categories", 50), ("employees", 100), ("locations", 100)]
)
def test_name_length_counts_trimmed_text(client, list_name, max_length):
    url = f"/api/{list_name}/"
    longest = "x" * max_length
    assert client.post(url, json={"name": f"  {longest}  "}).status_code == 201
    response = client.post(url, json={"name": longest + "y"})
    assert response.status_code == 422
    assert response.json["errors"][0]["type"] == "string_too_long"


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "   "},
        {"name": None},
        {"name": 5},
        {},
        {"name": "Annex", "extra": 1},
        ["Annex"],
    ],
)
@pytest.mark.parametrize("list_name", LISTS)
def test_invalid_body(client, list_name, body):
    response = client.post(f"/api/{list_name}/", json=body)
    assert response.status_code == 422
    assert response.json["code"] == "validation_error"
    assert response.json["message"] == "Invalid request"
    assert response.json["errors"]
    assert "url" not in response.json["errors"][0]


def test_invalid_rename_body(client):
    response = client.patch("/api/categories/1", json={"name": "  "})
    assert response.status_code == 422
    assert client.get("/api/categories/1").json["name"] == "Laptop"
