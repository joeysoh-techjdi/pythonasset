"""``flask seed``: sample locations, employees and assets.

Assets are added through ``services.assets.create_asset``, so the guards and
the unique index apply to them as to any other asset.
"""

from __future__ import annotations

import random
import re
from collections.abc import Sequence
from dataclasses import dataclass

import click
from flask.cli import with_appcontext
from sqlalchemy.orm import Session

from assetapp.brands import BRANDS
from assetapp.db import get_session
from assetapp.errors import DuplicateError
from assetapp.models import HolderType
from assetapp.schemas import AssetCreate, HolderRef
from assetapp.services import assets, lists
from assetapp.services.lists import LISTS

LOCATIONS = (
    "HQ Floor 1",
    "HQ Floor 2",
    "HQ Floor 3",
    "HQ Server Room",
    "HQ Storeroom",
    "Branch Office North",
    "Branch Office East",
    "Warehouse",
    "Training Room",
    "IT Repair Desk",
)

EMPLOYEES = (
    "Daniel Tan",
    "Grace Okafor",
    "Pat Lee",
    "Aisha Rahman",
    "Marco Rossi",
    "Mei Ling Chen",
    "Arjun Nair",
    "Sofia Garcia",
    "Kwame Mensah",
    "Hana Suzuki",
    "Liam O'Brien",
    "Nur Aisyah",
    "Ethan Wong",
    "Priya Sharma",
    "Lucas Silva",
    "Fatimah Zahra",
    "Olivia Brown",
    "Ravi Kumar",
    "Chloe Lim",
    "Jonas Weber",
)

# Brands and models that fit each default category. A category without an
# entry here gets a brand from BRANDS and no model.
CATALOG: dict[str, tuple[tuple[str, str], ...]] = {
    "laptop": (
        ("Apple", "MacBook Air 13-inch"),
        ("Apple", "MacBook Pro 14-inch"),
        ("Dell", "Latitude 5450"),
        ("Dell", "XPS 13"),
        ("HP", "EliteBook 840"),
        ("Lenovo", "ThinkPad T14"),
        ("Lenovo", "ThinkPad X1 Carbon"),
        ("Microsoft", "Surface Laptop"),
    ),
    "desktop": (
        ("Dell", "OptiPlex Micro"),
        ("HP", "Elite Mini 800"),
        ("Lenovo", "ThinkCentre M90q"),
        ("Apple", "Mac mini"),
        ("Apple", "iMac 24-inch"),
    ),
    "monitor": (
        ("Dell", "UltraSharp 27"),
        ("LG", "UltraFine 27"),
        ("Samsung", "ViewFinity S8"),
        ("BenQ", "PD2705U"),
        ("HP", "E27 G5"),
        ("Philips", "27E1N"),
    ),
    "phone": (
        ("Apple", "iPhone 15"),
        ("Apple", "iPhone 16"),
        ("Samsung", "Galaxy S24"),
        ("Samsung", "Galaxy A55"),
        ("Google", "Pixel 9"),
    ),
    "printer": (
        ("HP", "LaserJet Pro 4002dn"),
        ("Brother", "HL-L5210DN"),
        ("Canon", "imageCLASS MF455dw"),
        ("Epson", "WorkForce Pro WF-4830"),
        ("Kyocera", "ECOSYS PA4500x"),
    ),
}

LOAN_SHARE = 1 / 3  # about a third of the assets are on loan to an employee
MAX_SERIAL_TRIES = 20


@dataclass
class SeedResult:
    locations: int = 0
    employees: int = 0
    assets: int = 0


def _add_missing(session: Session, slug: str, names: Sequence[str]) -> int:
    spec = LISTS[slug]
    existing = {item.name.casefold() for item in lists.list_items(session, spec)}
    missing = [name for name in names if name.casefold() not in existing]
    for name in missing:
        lists.create_item(session, spec, name)
    return len(missing)


def _serial_prefix(category: str) -> str:
    letters = re.sub(r"[^A-Za-z]", "", category).upper()
    return (letters[:3] or "AST").ljust(3, "X")


def seed(session: Session, asset_count: int, rng: random.Random) -> SeedResult:
    """Add the sample holders that are missing, then ``asset_count`` assets."""
    result = SeedResult(
        locations=_add_missing(session, "locations", LOCATIONS),
        employees=_add_missing(session, "employees", EMPLOYEES),
    )
    categories = [(c.id, c.name) for c in lists.list_items(session, LISTS["categories"])]
    locations = [loc.id for loc in lists.list_items(session, LISTS["locations"])]
    employees = [emp.id for emp in lists.list_items(session, LISTS["employees"])]
    if not categories:
        raise click.ClickException("There are no categories. Add one first.")

    for _ in range(asset_count):
        category_id, category_name = rng.choice(categories)
        catalog = CATALOG.get(category_name.casefold())
        brand, model = rng.choice(catalog) if catalog else (rng.choice(BRANDS), None)
        if rng.random() < LOAN_SHARE:
            holder = HolderRef(type=HolderType.EMPLOYEE, id=rng.choice(employees))
        else:
            holder = HolderRef(type=HolderType.LOCATION, id=rng.choice(locations))
        prefix = _serial_prefix(category_name)
        for _try in range(MAX_SERIAL_TRIES):
            data = AssetCreate(
                serial_number=f"{prefix}-{rng.randrange(1_000_000):06d}",
                category_id=category_id,
                brand=brand,
                description=model,
                holder=holder,
            )
            try:
                assets.create_asset(session, data)
            except DuplicateError:
                continue  # that serial number is taken: try another
            result.assets += 1
            break
        else:
            raise click.ClickException("Could not find an unused serial number.")
    return result


@click.command("seed")
@click.option(
    "--assets",
    "asset_count",
    default=100,
    show_default=True,
    type=click.IntRange(min=0),
    help="How many assets to add.",
)
@click.option(
    "--random-seed",
    type=int,
    default=None,
    help="Seed for the random choices, for repeatable data.",
)
@with_appcontext
def seed_command(asset_count: int, random_seed: int | None) -> None:
    """Add sample locations, employees and assets."""
    result = seed(get_session(), asset_count, random.Random(random_seed))
    click.echo(
        f"Added {result.locations} locations, {result.employees} employees "
        f"and {result.assets} assets."
    )
