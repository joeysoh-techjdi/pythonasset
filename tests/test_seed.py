"""``flask seed``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from assetapp import create_app
from assetapp.db import get_engine, init_db
from assetapp.models import Asset, Employee, HolderType, Location
from assetapp.seed import CATALOG, EMPLOYEES, LOCATIONS


def _seed(runner, *args: str):
    result = runner.invoke(args=["seed", *args])
    assert result.exit_code == 0, result.output
    return result


def _shape(session) -> list[tuple]:
    assets = session.scalars(select(Asset).where(Asset.active()).order_by(Asset.id)).all()
    return [
        (a.serial_number, a.category_id, a.brand, a.description, a.holder_type, a.holder_id)
        for a in assets
    ]


def test_seed_adds_holders_and_assets(runner, session):
    result = _seed(runner, "--assets", "20", "--random-seed", "1")
    assert result.output == "Added 10 locations, 20 employees and 20 assets.\n"

    assert session.scalars(select(Location.name).order_by(Location.id)).all() == list(LOCATIONS)
    assert session.scalars(select(Employee.name).order_by(Employee.id)).all() == list(EMPLOYEES)
    assets = session.scalars(select(Asset)).all()
    assert len(assets) == 20
    for asset in assets:
        assert asset.holder is not None  # every holder exists
        assert asset.category is not None
        catalog = CATALOG[asset.category.name.casefold()]
        assert (asset.brand, asset.description) in catalog  # fits its category
    on_loan = [a for a in assets if a.holder_type is HolderType.EMPLOYEE]
    assert 0 < len(on_loan) < len(assets)


def test_seed_is_repeatable_with_a_random_seed(runner, session, tmp_path):
    _seed(runner, "--assets", "15", "--random-seed", "7")

    other = create_app({"TESTING": True, "DATABASE": str(tmp_path / "other.sqlite")})
    with other.app_context():
        init_db()
    _seed(other.test_cli_runner(), "--assets", "15", "--random-seed", "7")
    with Session(get_engine(other)) as other_session:
        assert _shape(other_session) == _shape(session)
    get_engine(other).dispose()


def test_seed_twice_adds_assets_but_not_holders(runner, session):
    _seed(runner, "--assets", "20", "--random-seed", "1")
    second = _seed(runner, "--assets", "20", "--random-seed", "1")
    assert second.output == "Added 0 locations, 0 employees and 20 assets.\n"
    assert len(session.scalars(select(Location)).all()) == 10
    assert len(session.scalars(select(Employee)).all()) == 20
    shape = _shape(session)
    assert len(shape) == 40
    assert len({serial.casefold() for serial, *_ in shape}) == 40  # duplicates were retried


def test_seed_default_count(runner):
    result = _seed(runner, "--random-seed", "3")
    assert result.output.endswith("and 100 assets.\n")


def test_seed_without_categories_fails(client, runner):
    for category_id in range(1, 6):
        client.delete(f"/api/categories/{category_id}")
    result = runner.invoke(args=["seed", "--assets", "1"])
    assert result.exit_code != 0
    assert "There are no categories" in result.output


def test_seed_uses_any_brand_for_a_new_category(client, runner, session):
    for category_id in range(1, 6):
        client.delete(f"/api/categories/{category_id}")
    client.post("/api/categories/", json={"name": "Headset"})
    _seed(runner, "--assets", "3", "--random-seed", "2")
    serials = [s for s, *_ in _shape(session)]
    assert all(s.startswith("HEA-") for s in serials)
