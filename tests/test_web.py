"""The server-rendered pages."""

from __future__ import annotations

import html
import re

import pytest
from helpers import at, lent_to

from assetapp import create_app
from assetapp.brands import BRANDS, ranked_brands
from assetapp.db import get_engine, init_db


def _text(response) -> str:
    return response.get_data(as_text=True)


def _flashes(response) -> list[str]:
    return [
        html.unescape(m)
        for m in re.findall(r'<p class="flash flash-\w+"[^>]*>([^<]*)</p>', _text(response))
    ]


def _field_error(response, field: str) -> str:
    match = re.search(
        rf'<p id="{field}-error" class="error field-error">([^<]*)</p>', _text(response)
    )
    assert match, f"no error beside {field}"
    return html.unescape(match.group(1))


def _form(**fields: str) -> dict[str, str]:
    form = {
        "serial_number": "SN-1",
        "category_id": "1",
        "brand": "Acme",
        "holder": "location:1",
        "description": "",
    }
    return form | fields


# ----------------------------------------------------------------- rendering


@pytest.mark.parametrize(
    "url",
    [
        "/",
        "/assets/new",
        "/assets/1/edit",
        "/admin/categories",
        "/admin/employees",
        "/admin/locations",
        "/admin/categories/1/edit",
    ],
)
def test_pages_render(client, api, url):
    api.asset()
    response = client.get(url)
    assert response.status_code == 200
    assert response.content_type == "text/html; charset=utf-8"
    assert "Asset Management" in _text(response)


def test_admin_home_redirects_to_categories(client):
    response = client.get("/admin/")
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/categories"


@pytest.mark.parametrize(
    "url", ["/admin/vendors", "/assets/9/edit", "/admin/categories/99/edit", "/nothing"]
)
def test_missing_pages_are_html_404(client, url):
    response = client.get(url)
    assert response.status_code == 404
    assert response.content_type.startswith("text/html")


def test_empty_table(client):
    page = _text(client.get("/"))
    assert "No assets yet." in page
    assert 'aria-label="Pages"' not in page


def test_table_shows_holder_and_on_loan(client, api):
    daniel = api.employee("Daniel Tan")
    api.asset("SN-1", description="13-inch")
    api.asset("SN-2", holder=lent_to(daniel))
    page = _text(client.get("/"))
    assert "<td>Store</td>" in page
    assert "<td>Daniel Tan (on loan)</td>" in page
    assert "13-inch" in page


def test_user_text_is_escaped(client, api):
    hq = api.location("<b>HQ</b>")
    api.asset("<b>SN</b>", brand="<i>Acme</i>", description="<script>x</script>", holder=at(hq))
    page = _text(client.get("/"))
    for raw in ("<b>", "<i>", "<script>"):
        assert raw not in page
    assert "&lt;b&gt;SN&lt;/b&gt;" in page
    assert "&lt;script&gt;x&lt;/script&gt;" in page
    assert "&lt;b&gt;HQ&lt;/b&gt;" in page


def test_delete_confirmation_text_is_a_safe_javascript_string(client, api):
    api.asset("x'); alert('1")
    page = _text(client.get("/"))
    (onsubmit,) = re.findall(r"onsubmit='([^']*)'", page)
    assert onsubmit == 'return confirm("Delete asset x\\u0027); alert(\\u00271?")'


# ------------------------------------------------------------ sort and pages


def _sort_link(page: str, label: str) -> tuple[str | None, str]:
    match = re.search(
        rf'<th scope="col"( aria-sort="\w+")?>\s*<a href="([^"]*)" class="sort-link">{label}</a>',
        page,
    )
    assert match, label
    return match.group(1), html.unescape(match.group(2))


def test_sort_headers_cycle(client):
    assert _sort_link(_text(client.get("/")), "Category") == (None, "/?sort=category")
    page = _text(client.get("/?sort=category"))
    assert _sort_link(page, "Category") == (
        ' aria-sort="ascending"',
        "/?sort=category&order=desc",
    )
    assert _sort_link(page, "Brand") == (None, "/?sort=brand")
    page = _text(client.get("/?sort=category&order=desc"))
    assert _sort_link(page, "Category") == (' aria-sort="descending"', "/")


def test_sort_link_keeps_page_size_and_goes_to_page_1(client):
    page = _text(client.get("/?page_size=10&page=1"))
    assert _sort_link(page, "Brand") == (None, "/?sort=brand&page_size=10")


def test_table_is_sorted(client, api):
    api.asset("SN-1", brand="zeta")
    api.asset("SN-2", brand="Alpha")
    page = _text(client.get("/?sort=brand"))
    assert page.index("SN-2") < page.index("SN-1")


@pytest.fixture
def twenty_five(api):
    for n in range(1, 26):
        api.asset(f"SN-{n:02d}")


def test_pagination(client, twenty_five):
    page = _text(client.get("/?page_size=10&page=2"))
    assert "Showing 11–20 of 25" in page
    assert "Page 2 of 3" in page
    assert "SN-11" in page
    assert "SN-10" not in page
    links = {
        label: html.unescape(href)
        for href, label in re.findall(r'<a href="([^"]*)" class="btn btn-small">(\w+)</a>', page)
    }
    assert links["First"] == "/?page_size=10"
    assert links["Previous"] == "/?page_size=10"
    assert links["Next"] == "/?page=3&page_size=10"
    assert links["Last"] == "/?page=3&page_size=10"

    last = _text(client.get("/?page_size=10&page=3"))
    assert "Showing 21–25 of 25" in last
    assert '<span class="btn btn-small" aria-disabled="true">Next</span>' in last


def test_rows_per_page_links(client, twenty_five):
    page = _text(client.get("/"))
    assert "Showing 1–20 of 25" in page
    assert '<a href="/?page_size=10">10</a>' in page
    assert "<strong>20</strong>" in page


def test_page_past_the_end_goes_to_the_last_page(client, twenty_five):
    response = client.get("/?page=9&page_size=10&sort=brand")
    assert response.status_code == 302
    assert response.headers["Location"] == "/?sort=brand&page=3&page_size=10"


def test_bad_list_query_falls_back_to_defaults(client, api):
    api.asset()
    response = client.get("/?sort=nope&page=x")
    assert response.status_code == 200
    assert "SN-1" in _text(response)


# ---------------------------------------------------------------- add, edit


def test_new_form_lists_choices(client, api):
    api.location("HQ Floor 2")
    api.employee("Daniel Tan")
    page = _text(client.get("/assets/new"))
    assert '<option value="1">Laptop</option>' in page
    assert '<optgroup label="Locations">' in page
    assert '<option value="location:1">HQ Floor 2</option>' in page
    assert '<optgroup label="Employees (on loan)">' in page
    assert '<option value="employee:1">Daniel Tan</option>' in page
    assert '<datalist id="brand-suggestions">' in page
    assert all(f'<option value="{html.escape(b)}">' in page for b in BRANDS)


def test_add_follows_post_redirect_get(client, api):
    api.store()
    response = client.post("/assets/new", data=_form())
    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    page = client.get("/")
    assert _flashes(page) == ["Asset SN-1 added."]
    assert client.get("/api/assets/1").json["holder"]["name"] == "Store"


def test_add_lends_to_an_employee(client, api):
    daniel = api.employee("Daniel Tan")
    client.post("/assets/new", data=_form(holder=f"employee:{daniel['id']}"))
    assert "Daniel Tan (on loan)" in _text(client.get("/"))


def test_add_errors_re_render_with_values_kept(client, api):
    api.store()
    response = client.post(
        "/assets/new",
        data=_form(serial_number="  ", category_id="", holder="", brand="Typed <brand>"),
    )
    assert response.status_code == 422
    for field in ("serial_number", "category_id", "holder"):
        assert _field_error(response, field) == "This field is required."
    page = _text(response)
    assert 'value="Typed &lt;brand&gt;"' in page
    assert 'aria-invalid="true" aria-describedby="serial_number-error"' in page


def test_add_duplicate_serial_number_is_shown_by_the_field(client, api):
    api.asset("SN-1")
    response = client.post("/assets/new", data=_form(serial_number="sn-1", brand="Kept"))
    assert response.status_code == 409
    assert _field_error(response, "serial_number") == "Serial number 'sn-1' is already in use"
    assert 'value="Kept"' in _text(response)


def test_add_with_deleted_holder_is_shown_by_the_field(client, api):
    pat = api.employee("Pat Lee")
    client.delete(f"/api/employees/{pat['id']}")
    response = client.post("/assets/new", data=_form(holder=f"employee:{pat['id']}"))
    assert response.status_code == 422
    assert _field_error(response, "holder") == "Employee 'Pat Lee' has been deleted"


def test_edit_form_is_filled_in(client, api):
    daniel = api.employee("Daniel Tan")
    api.asset("SN-7", brand="Dell", category_id=3, description="27-inch", holder=lent_to(daniel))
    page = _text(client.get("/assets/1/edit"))
    assert 'value="SN-7"' in page
    assert 'value="Dell"' in page
    assert 'value="27-inch"' in page
    assert '<option value="3" selected>Monitor</option>' in page
    assert '<option value="employee:1" selected>Daniel Tan</option>' in page
    assert '<input type="hidden" name="version" value="1">' in page


def test_edit_follows_post_redirect_get(client, api):
    api.asset(description="Old")
    response = client.post("/assets/1/edit", data=_form(brand="HP", version="1"))
    assert response.status_code == 302
    assert _flashes(client.get("/")) == ["Asset SN-1 saved."]
    asset = client.get("/api/assets/1").json
    assert (asset["brand"], asset["description"], asset["version"]) == ("HP", None, 2)


def test_edit_errors_re_render(client, api):
    api.asset()
    response = client.post("/assets/1/edit", data=_form(brand="", version="1"))
    assert response.status_code == 422
    assert _field_error(response, "brand") == "This field is required."
    assert client.get("/api/assets/1").json["version"] == 1


def test_edit_version_conflict(client, api):
    api.asset()
    client.patch("/api/assets/1", json={"brand": "Changed elsewhere", "version": 1})
    response = client.post("/assets/1/edit", data=_form(brand="Mine", version="1"))
    assert response.status_code == 409
    page = _text(response)
    assert "Someone else changed this asset after you opened it." in page
    assert '<a href="/assets/1/edit">Load the latest version</a>' in page
    assert 'value="Mine"' in page
    assert client.get("/api/assets/1").json["brand"] == "Changed elsewhere"


def test_edit_of_a_deleted_asset_flashes_and_redirects(client, api):
    api.asset()
    client.delete("/api/assets/1?version=1")
    response = client.post("/assets/1/edit", data=_form(version="1"), follow_redirects=True)
    assert _flashes(response) == ["Asset 1 not found"]


# --------------------------------------------------------------------- delete


def test_delete_returns_to_the_same_page_and_sort(client, twenty_five):
    form = {"version": "1", "sort": "brand", "order": "desc", "page": "2", "page_size": "10"}
    response = client.post("/assets/12/delete", data=form)
    assert response.status_code == 302
    assert response.headers["Location"] == "/?sort=brand&order=desc&page=2&page_size=10"
    assert _flashes(client.get("/")) == ["Asset SN-12 deleted."]
    assert client.get("/api/assets/12").status_code == 404


def test_delete_with_a_stale_version_is_flashed(client, api):
    api.asset()
    client.patch("/api/assets/1", json={"brand": "HP", "version": 1})
    response = client.post("/assets/1/delete", data={"version": "1"}, follow_redirects=True)
    assert _flashes(response) == [
        "Asset 1 has changed since you loaded it (you sent version 1; it is now at version 2)."
    ]
    assert client.get("/api/assets/1").status_code == 200


def test_delete_of_a_missing_asset_is_flashed(client):
    response = client.post("/assets/9/delete", data={"version": "1"}, follow_redirects=True)
    assert _flashes(response) == ["Asset 9 not found"]


def test_delete_without_a_version_is_flashed(client, api):
    api.asset()
    response = client.post("/assets/1/delete", data={}, follow_redirects=True)
    assert "no valid version" in _flashes(response)[0]
    assert client.get("/api/assets/1").status_code == 200


def test_delete_button_asks_first(client, api):
    api.asset()
    page = _text(client.get("/"))
    assert "return confirm(&#34;" not in page  # tojson output is not escaped again
    assert "onsubmit='return confirm(\"Delete asset SN-1?\")'" in page
    assert '<input type="hidden" name="version" value="1">' in page


# ---------------------------------------------------------------------- admin


def test_admin_tabs(client):
    page = _text(client.get("/admin/employees"))
    assert '<a href="/admin/employees" aria-current="page">Employees</a>' in page
    assert '<a href="/admin/categories">Categories</a>' in page


def test_admin_add(client):
    response = client.post("/admin/locations", data={"name": " HQ Floor 2 "})
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/locations"
    page = client.get("/admin/locations")
    assert _flashes(page) == ["Location 'HQ Floor 2' added."]
    assert '<td class="col-text">HQ Floor 2</td>' in _text(page)


def test_admin_add_errors(client):
    response = client.post("/admin/categories", data={"name": "  "})
    assert response.status_code == 422
    assert _field_error(response, "name") == "This field is required."

    response = client.post("/admin/categories", data={"name": "laptop"})
    assert response.status_code == 409
    assert _field_error(response, "name") == "Category 'laptop' already exists"
    assert 'value="laptop"' in _text(response)


def test_admin_rename(client):
    response = client.post("/admin/categories/1/edit", data={"name": "Notebook"})
    assert response.status_code == 302
    assert _flashes(client.get("/admin/categories")) == ["Category 'Laptop' renamed to 'Notebook'."]
    assert client.get("/api/categories/1").json["name"] == "Notebook"


def test_admin_rename_errors(client):
    response = client.post("/admin/categories/1/edit", data={"name": "desktop"})
    assert response.status_code == 409
    assert _field_error(response, "name") == "Category 'desktop' already exists"
    response = client.post("/admin/categories/1/edit", data={"name": "x" * 51})
    assert response.status_code == 422


def test_admin_delete(client):
    response = client.post("/admin/categories/5/delete", follow_redirects=True)
    assert _flashes(response) == ["Category 'Printer' deleted."]
    assert '<td class="col-text">Printer</td>' not in _text(response)
    assert '<td class="col-text">Phone</td>' in _text(response)


def test_admin_delete_in_use_is_flashed(client, api):
    api.asset("SN-1")
    api.asset("SN-2")
    response = client.post("/admin/categories/1/delete", follow_redirects=True)
    assert _flashes(response) == [
        "Category 'Laptop' is used by 2 assets. Move or delete them first."
    ]
    assert client.get("/api/categories/1").status_code == 200


def test_admin_delete_missing_is_flashed(client):
    response = client.post("/admin/employees/9/delete", follow_redirects=True)
    assert _flashes(response) == ["Employee 9 not found"]


# ----------------------------------------------------------------------- CSRF


@pytest.fixture
def csrf_client(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "csrf.sqlite"),
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test",
        }
    )
    with app.app_context():
        init_db()
    yield app.test_client()
    get_engine(app).dispose()


def test_post_without_csrf_token_is_refused(csrf_client):
    response = csrf_client.post("/admin/categories", data={"name": "Tablet"})
    assert response.status_code == 400
    assert "CSRF" in _text(response)
    assert all(c["name"] != "Tablet" for c in csrf_client.get("/api/categories/").json)


def test_post_with_csrf_token_is_accepted(csrf_client):
    page = _text(csrf_client.get("/admin/categories"))
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    response = csrf_client.post("/admin/categories", data={"name": "Tablet", "csrf_token": token})
    assert response.status_code == 302


def test_api_is_exempt_from_csrf(csrf_client):
    response = csrf_client.post("/api/categories/", json={"name": "Tablet"})
    assert response.status_code == 201


# --------------------------------------------------------------------- brands


def test_brands_are_sorted_ignoring_case_without_duplicates():
    assert list(BRANDS) == sorted(BRANDS, key=str.casefold)
    assert len({b.casefold() for b in BRANDS}) == len(BRANDS)


def test_ranked_brands_puts_the_most_used_first():
    ranked = ranked_brands({"hp": 2, "Acme": 2, "DELL": 1, "dell": 3, "Zeta": 1})
    # Dell 4 (one brand, BRANDS spelling); then A to Z; then the unused, A to Z.
    assert ranked[:5] == ["Dell", "Acme", "HP", "Zeta", "Acer"]
    assert sorted(ranked, key=str.casefold) == sorted([*BRANDS, "Acme", "Zeta"], key=str.casefold)
    assert ranked_brands({}) == list(BRANDS)


def _brand_options(page: str) -> list[str]:
    datalist = re.search(r'<datalist id="brand-suggestions">(.*?)</datalist>', page, re.S)
    assert datalist
    return [html.unescape(v) for v in re.findall(r'<option value="([^"]*)">', datalist.group(1))]


def test_brand_suggestions_list_active_assets_brands_first(client, api):
    api.asset("SN-1", brand="hp")
    api.asset("SN-2", brand="HP")
    api.asset("SN-3", brand="Acme & Co")
    deleted = api.asset("SN-4", brand="Zebra")
    client.delete(f"/api/assets/{deleted['id']}?version=1")
    page = _text(client.get("/assets/new"))
    options = _brand_options(page)
    assert options[:3] == ["HP", "Acme & Co", "Acer"]
    assert options.count("Zebra") == 1
    assert len(options) == len(BRANDS) + 1


def test_brand_field_loads_the_autocomplete_script(client):
    page = _text(client.get("/assets/new"))
    assert '<script src="/static/autocomplete.js" defer></script>' in page
    brand = re.search(r'<input id="brand"[^>]*>', page)
    assert brand
    assert 'list="brand-suggestions"' in brand.group(0)
    assert "data-autocomplete" in brand.group(0)
    with client.get("/static/autocomplete.js") as script:  # closes the file it sends
        assert script.status_code == 200
