"""The schema: names, partial unique indexes, the CHECK constraint, the foreign key."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from assetapp.db import DEFAULT_CATEGORIES, init_db
from assetapp.models import Asset, Category, HolderType, Location


def _sql(session: Session, kind: str, name: str) -> str:
    sql = session.scalar(
        text("SELECT sql FROM sqlite_master WHERE type = :kind AND name = :name"),
        {"kind": kind, "name": name},
    )
    assert sql is not None, f"no {kind} named {name}"
    return str(sql)


def test_tables_and_constraint_names(session):
    assets = _sql(session, "table", "assets")
    assert "CONSTRAINT pk_assets PRIMARY KEY (id)" in assets
    assert (
        "CONSTRAINT fk_assets_category_id_categories FOREIGN KEY(category_id) "
        "REFERENCES categories (id)"
    ) in assets
    assert "CONSTRAINT ck_assets_holder_type CHECK (holder_type IN ('employee', 'location'))" in (
        assets
    )
    assert 'serial_number VARCHAR(100) COLLATE "NOCASE" NOT NULL' in assets
    for table in ("categories", "employees", "locations"):
        assert f"CONSTRAINT pk_{table} PRIMARY KEY (id)" in _sql(session, "table", table)


@pytest.mark.parametrize(
    ("index", "sql"),
    [
        (
            "uq_assets_serial_number_active",
            "CREATE UNIQUE INDEX uq_assets_serial_number_active ON assets (serial_number) "
            "WHERE deleted_at IS NULL",
        ),
        (
            "uq_categories_name_active",
            "CREATE UNIQUE INDEX uq_categories_name_active ON categories (name) "
            "WHERE deleted_at IS NULL",
        ),
        (
            "uq_locations_name_active",
            "CREATE UNIQUE INDEX uq_locations_name_active ON locations (name) "
            "WHERE deleted_at IS NULL",
        ),
        ("ix_assets_holder", "CREATE INDEX ix_assets_holder ON assets (holder_type, holder_id)"),
    ],
)
def test_indexes(session, index, sql):
    assert _sql(session, "index", index) == sql


def test_employee_names_are_not_unique(session):
    indexes = session.scalars(
        text("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'employees'")
    ).all()
    assert indexes == []


def test_foreign_keys_are_on(session):
    assert session.scalar(text("PRAGMA foreign_keys")) == 1


def _raw_asset(session: Session, **overrides: object) -> None:
    values = {"serial": "SN-1", "category": 1, "type": "location", "holder": 1} | overrides
    session.execute(
        text(
            "INSERT INTO assets (serial_number, category_id, brand, holder_type, holder_id) "
            "VALUES (:serial, :category, 'Acme', :type, :holder)"
        ),
        values,
    )
    session.commit()


def test_category_foreign_key_is_enforced(session):
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        _raw_asset(session, category=999)


def test_holder_type_check_constraint(session):
    with pytest.raises(IntegrityError, match="CHECK"):
        _raw_asset(session, type="vendor")


def test_holder_type_is_stored_as_its_value(session):
    _raw_asset(session)
    asset = session.scalars(select(Asset)).one()
    assert asset.holder_type is HolderType.LOCATION
    assert session.scalar(text("SELECT holder_type FROM assets")) == "location"


def test_partial_unique_index_ignores_case_and_deleted_rows(session):
    _raw_asset(session, serial="sn-1")
    with pytest.raises(IntegrityError, match="UNIQUE"):
        _raw_asset(session, serial="SN-1")
    session.rollback()
    session.execute(text("UPDATE assets SET deleted_at = CURRENT_TIMESTAMP"))
    session.commit()
    _raw_asset(session, serial="SN-1")  # a deleted row's serial number can be used again


def test_defaults_and_timestamps(session):
    _raw_asset(session)
    asset = session.scalars(select(Asset)).one()
    assert asset.version == 1
    assert asset.deleted_at is None
    assert asset.created_at.tzinfo is UTC
    assert abs((datetime.now(UTC) - asset.created_at).total_seconds()) < 60
    assert asset.updated_at == asset.created_at


def test_utc_datetime_round_trip(session):
    location = Location(name="HQ", deleted_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC))
    session.add(location)
    session.commit()
    assert session.scalar(text("SELECT deleted_at FROM locations")) == "2026-01-02 03:04:05.000000"
    session.expire_all()
    assert location.deleted_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_default_categories(session):
    names = session.scalars(select(Category.name).order_by(Category.id)).all()
    assert tuple(names) == DEFAULT_CATEGORIES


def test_init_db_is_safe_to_run_twice(app, runner, session):
    result = runner.invoke(args=["init-db"])
    assert result.exit_code == 0, result.output
    assert "Initialized the database" in result.output
    assert session.scalar(select(func.count()).select_from(Category)) == 5


def test_deleting_every_category_does_not_bring_the_defaults_back(app, session):
    session.execute(text("UPDATE categories SET deleted_at = CURRENT_TIMESTAMP"))
    session.commit()
    with app.app_context():
        init_db()
    assert session.scalar(select(func.count()).select_from(Category)) == 5
    assert session.scalar(select(func.count()).where(Category.active())) == 0
