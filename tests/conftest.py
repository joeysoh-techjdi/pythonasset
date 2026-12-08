"""Fixtures in the shape of Flask's testing docs, plus SQL tools for the guard tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient, FlaskCliRunner
from helpers import Api
from sqlalchemy import event
from sqlalchemy.orm import Session

from assetapp import create_app
from assetapp.db import get_engine, init_db
from assetapp.services import lists
from assetapp.services.lists import LISTS

type JSON = dict[str, Any]
type RunBefore = Callable[[str, Callable[[], None]], AbstractContextManager[list[str]]]


@pytest.fixture
def app(tmp_path: Path) -> Iterator[Flask]:
    # A file, not :memory:, because the race tests need a second connection.
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "test.sqlite"),
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test",
        }
    )
    with app.app_context():
        init_db()
    yield app
    get_engine(app).dispose()  # releases the file, so tmp_path can be removed


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def runner(app: Flask) -> FlaskCliRunner:
    return app.test_cli_runner()


@pytest.fixture
def session(app: Flask) -> Iterator[Session]:
    """A session of its own, outside any request: a separate connection."""
    with Session(get_engine(app)) as session:
        yield session


@pytest.fixture
def sql_log(app: Flask) -> Iterator[list[str]]:
    """Every statement the engine runs from now on."""
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    engine = get_engine(app)
    event.listen(engine, "before_cursor_execute", record)
    yield statements
    event.remove(engine, "before_cursor_execute", record)


@pytest.fixture
def run_before(app: Flask) -> RunBefore:
    """``with run_before(prefix, action):`` calls ``action()`` just before the
    first statement that starts with ``prefix`` runs.

    The action runs on another connection and commits, so it lands exactly in
    the gap a check-then-write implementation would leave.
    """
    engine = get_engine(app)

    @contextmanager
    def run_before(prefix: str, action: Callable[[], None]) -> Iterator[list[str]]:
        fired: list[str] = []

        def listener(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
            if not fired and statement.startswith(prefix):
                fired.append(statement)
                action()

        event.listen(engine, "before_cursor_execute", listener)
        try:
            yield fired
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        assert fired, f"no statement started with {prefix!r}"

    return run_before


@pytest.fixture
def delete_elsewhere(app: Flask) -> Callable[[str, int], Callable[[], None]]:
    """An action for ``run_before``: delete a list item through a second session."""

    def make(list_name: str, item_id: int) -> Callable[[], None]:
        def action() -> None:
            with Session(get_engine(app)) as other:
                lists.delete_item(other, LISTS[list_name], item_id)

        return action

    return make


@pytest.fixture
def api(client: FlaskClient) -> Api:
    return Api(client)
