"""Categories, employees and locations: one implementation for all three lists."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from sqlalchemy import collate, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, with_parent

from assetapp.errors import DuplicateError, InUseError, NotFoundError, plural
from assetapp.models import Asset, Category, Employee, ListModel, Location
from assetapp.schemas import CategoryIn, EmployeeIn, LocationIn
from assetapp.services.guards import is_unique_violation, rowcount


@dataclass(frozen=True)
class ListSpec:
    slug: str  # URL segment: "categories"
    model: type[ListModel]
    schema: type[CategoryIn] | type[EmployeeIn] | type[LocationIn]
    label: str  # "Category"
    title: str  # "Categories"
    in_use: str  # "Category 'Laptop' is used by 2 assets"

    @property
    def max_length(self) -> int:
        return 50 if self.model is Category else 100


LISTS: dict[str, ListSpec] = {
    spec.slug: spec
    for spec in (
        ListSpec("categories", Category, CategoryIn, "Category", "Categories", "is used by"),
        ListSpec("employees", Employee, EmployeeIn, "Employee", "Employees", "still has"),
        ListSpec("locations", Location, LocationIn, "Location", "Locations", "still has"),
    )
}


def list_items(session: Session, spec: ListSpec) -> Sequence[ListModel]:
    """Active rows, by name (ignoring case), then ID."""
    model = spec.model
    stmt = select(model).where(model.active()).order_by(collate(model.name, "NOCASE"), model.id)
    # cast: mypy joins the three model types to Base.
    return cast(Sequence[ListModel], session.scalars(stmt).all())


def get_item(session: Session, spec: ListSpec, item_id: int) -> ListModel:
    model = spec.model
    stmt = select(model).where(model.id == item_id, model.active())
    item = cast(ListModel | None, session.scalars(stmt).first())
    if item is None:
        raise NotFoundError(f"{spec.label} {item_id} not found")
    return item


def _duplicate(spec: ListSpec, name: str) -> DuplicateError:
    return DuplicateError(f"{spec.label} '{name}' already exists", field="name")


def create_item(session: Session, spec: ListSpec, name: str) -> ListModel:
    """EAFP: the partial unique index refuses a duplicate; nothing checks first."""
    item = spec.model(name=name)
    session.add(item)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_violation(exc):
            raise _duplicate(spec, name) from None
        raise
    return item


def rename_item(session: Session, spec: ListSpec, item_id: int, name: str) -> ListModel:
    model = spec.model
    stmt = (
        update(model)
        .where(model.id == item_id, model.active())
        .values(name=name)
        .execution_options(synchronize_session=False)
    )
    try:
        result = session.execute(stmt)
    except IntegrityError as exc:
        session.rollback()
        if is_unique_violation(exc):
            raise _duplicate(spec, name) from None
        raise
    if rowcount(result) == 0:
        session.rollback()
        raise NotFoundError(f"{spec.label} {item_id} not found")
    session.commit()
    return get_item(session, spec, item_id)


def delete_item(session: Session, spec: ListSpec, item_id: int) -> None:
    """Soft-delete a row, guarded: only while no active asset uses it.

    One statement: ``UPDATE … SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?
    AND deleted_at IS NULL AND NOT (EXISTS (SELECT 1 FROM assets WHERE …))``.
    """
    model = spec.model
    stmt = (
        update(model)
        .where(model.id == item_id, model.active(), ~model.assets.any(Asset.active()))
        .values(deleted_at=func.current_timestamp())
        .execution_options(synchronize_session=False)
    )
    if rowcount(session.execute(stmt)) == 1:
        session.commit()
        return
    session.rollback()
    item = get_item(session, spec, item_id)  # NotFoundError if missing or deleted
    count = session.scalar(
        select(func.count())
        .select_from(Asset)
        .where(with_parent(item, model.assets), Asset.active())
    )
    n = count or 0
    raise InUseError(
        f"{spec.label} '{item.name}' {spec.in_use} {plural(n, 'asset')}. "
        f"Move or delete {'it' if n == 1 else 'them'} first.",
        asset_count=n,
    )
