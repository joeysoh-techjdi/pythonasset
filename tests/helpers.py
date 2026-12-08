"""Helpers the tests import: ``from helpers import at, lent_to``."""

from __future__ import annotations

from typing import Any

from flask.testing import FlaskClient

type JSON = dict[str, Any]


class Api:
    """Shortcuts for creating rows through the JSON API."""

    def __init__(self, client: FlaskClient) -> None:
        self.client = client
        self._store: JSON | None = None

    def _post(self, url: str, body: JSON) -> JSON:
        response = self.client.post(url, json=body)
        assert response.status_code == 201, response.json
        assert response.json is not None
        return dict(response.json)

    def category(self, name: str) -> JSON:
        return self._post("/api/categories/", {"name": name})

    def employee(self, name: str) -> JSON:
        return self._post("/api/employees/", {"name": name})

    def location(self, name: str) -> JSON:
        return self._post("/api/locations/", {"name": name})

    def store(self) -> JSON:
        """A location for assets that need one, created on first use."""
        if self._store is None:
            self._store = self.location("Store")
        return self._store

    def asset(self, serial_number: str = "SN-1", **fields: Any) -> JSON:
        """An asset: in category 1 (Laptop) at the store, unless told otherwise."""
        body = {
            "serial_number": serial_number,
            "category_id": 1,
            "brand": "Acme",
            "holder": fields.pop("holder", None) or at(self.store()),
        }
        return self._post("/api/assets/", body | fields)

    def get(self, url: str) -> JSON:
        response = self.client.get(url)
        assert response.status_code == 200, response.json
        assert response.json is not None
        return dict(response.json)


def at(location: JSON) -> JSON:
    """The ``holder`` for an asset at this location."""
    return {"type": "location", "id": location["id"]}


def lent_to(employee: JSON) -> JSON:
    """The ``holder`` for an asset on loan to this employee."""
    return {"type": "employee", "id": employee["id"]}
