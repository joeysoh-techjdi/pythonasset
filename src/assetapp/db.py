"""The database engine, one session per request, and the ``init-db`` command.

This is the Flask tutorial's ``get_db()`` pattern, with SQLAlchemy instead of
``sqlite3``. The ``sqlite3`` driver's default transaction handling is kept: a
plain SELECT holds no lasting lock, and each guarded statement followed by
``commit()`` is one short write.
"""

from __future__ import annotations

from typing import Any, cast

import click
from flask import Flask, current_app, g
from flask.cli import with_appcontext
from sqlalchemy import URL, Engine, create_engine, event, func, select
from sqlalchemy.orm import Session

from assetapp.models import Base, Category

DEFAULT_CATEGORIES = ("Laptop", "Desktop", "Monitor", "Phone", "Printer")
_ENGINE_KEY = "assetapp.engine"


def _enable_foreign_keys(dbapi_connection: Any, connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


def make_engine(path: str) -> Engine:
    """An engine for the SQLite file at ``path``.

    The busy timeout lets one thread's write wait for another's instead of
    failing at once with "database is locked".
    """
    engine = create_engine(URL.create("sqlite", database=path), connect_args={"timeout": 5})
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def get_engine(app: Flask | None = None) -> Engine:
    app = app or current_app
    return cast(Engine, app.extensions[_ENGINE_KEY])


def get_session() -> Session:
    """The current request's session, created on first use."""
    if "db_session" not in g:
        g.db_session = Session(get_engine())
    return cast(Session, g.db_session)


def close_session(exc: BaseException | None = None) -> None:
    session: Session | None = g.pop("db_session", None)
    if session is not None:
        session.close()


def init_db(engine: Engine | None = None) -> None:
    """Create the tables, and the default categories when there are none.

    Safe to run again: existing tables are kept, and the defaults are only
    added while the ``categories`` table is empty, counting deleted rows.
    """
    engine = engine or get_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        if session.scalar(select(func.count()).select_from(Category)) == 0:
            session.add_all(Category(name=name) for name in DEFAULT_CATEGORIES)
            session.commit()


@click.command("init-db")
@with_appcontext
def init_db_command() -> None:
    """Create the database tables and the default categories."""
    init_db()
    click.echo(f"Initialized the database at {current_app.config['DATABASE']}.")


def init_app(app: Flask) -> None:
    app.extensions[_ENGINE_KEY] = make_engine(str(app.config["DATABASE"]))
    app.teardown_appcontext(close_session)
    app.cli.add_command(init_db_command)
