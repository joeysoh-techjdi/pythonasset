"""Assets: listing, and guarded create, update and delete with optimistic locking.

Each write is one statement whose WHERE clause holds every check it depends
on (the category, the holder, the version). Session rule: ``commit()`` or
``rollback()`` right after each guarded statement, before any re-read. The
guarded statements bypass the identity map, and committing expires the loaded
objects, so the re-read sees the new row.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    String,
    UnaryExpression,
    collate,
    func,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import QueryableAttribute, Session, contains_eager

from assetapp.errors import DuplicateError, NotFoundError, VersionConflictError
from assetapp.models import HOLDER_MODELS, Asset, Category
from assetapp.schemas import AssetCreate, AssetListQuery, AssetUpdate
from assetapp.services.guards import (
    active_exists,
    explain_reference,
    is_unique_violation,
    rowcount,
)


def _duplicate_serial(serial_number: str) -> DuplicateError:
    return DuplicateError(
        f"Serial number '{serial_number}' is already in use", field="serial_number"
    )


def _version_conflict(asset: Asset, sent: int) -> VersionConflictError:
    return VersionConflictError(
        f"Asset {asset.id} has changed since you loaded it "
        f"(you sent version {sent}; it is now at version {asset.version}).",
        current_version=asset.version,
    )


def list_assets(session: Session, query: AssetListQuery) -> tuple[Sequence[Asset], int]:
    """One page of active assets, and the number of active assets.

    Brand and category sort ignoring case. Ties fall back to ID, so pages
    never overlap.
    """
    total = session.scalar(select(func.count()).select_from(Asset).where(Asset.active())) or 0

    def ordered(column: ColumnElement[Any] | QueryableAttribute[Any]) -> UnaryExpression[Any]:
        return column.desc() if query.order == "desc" else column.asc()

    stmt = select(Asset).where(Asset.active())
    order_by: list[UnaryExpression[Any]] = []
    match query.sort:
        case "brand":
            order_by.append(ordered(Asset.brand))  # a NOCASE column
        case "category":
            stmt = stmt.outerjoin(Asset.category).options(contains_eager(Asset.category))
            order_by.append(ordered(collate(Category.name, "NOCASE")))
        case "id":
            pass
    order_by.append(ordered(Asset.id) if query.sort == "id" else Asset.id.asc())

    stmt = (
        stmt.order_by(*order_by).limit(query.page_size).offset((query.page - 1) * query.page_size)
    )
    return session.scalars(stmt).all(), total


def brand_usage(session: Session) -> dict[str, int]:
    """How many active assets each brand has. Case is ignored (a NOCASE column)."""
    stmt = select(Asset.brand, func.count()).where(Asset.active()).group_by(Asset.brand)
    return dict(session.execute(stmt).all())


def get_asset(session: Session, asset_id: int) -> Asset:
    asset = session.scalars(select(Asset).where(Asset.id == asset_id, Asset.active())).one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset {asset_id} not found")
    return asset


def create_asset(session: Session, data: AssetCreate) -> Asset:
    """``INSERT … SELECT … WHERE EXISTS (category) AND EXISTS (holder) RETURNING id``."""
    holder_model = HOLDER_MODELS[data.holder.type]
    stmt = (
        insert(Asset)
        .from_select(
            [
                Asset.serial_number,
                Asset.category_id,
                Asset.brand,
                Asset.description,
                Asset.holder_type,
                Asset.holder_id,
            ],
            select(
                literal(data.serial_number),
                literal(data.category_id),
                literal(data.brand),
                literal(data.description, String),
                literal(data.holder.type, Asset.holder_type.type),
                literal(data.holder.id),
            ).where(
                active_exists(Category, data.category_id),
                active_exists(holder_model, data.holder.id),
            ),
        )
        .returning(Asset.id)
    )
    try:
        new_id = session.scalar(stmt)
    except IntegrityError as exc:
        session.rollback()
        if is_unique_violation(exc):
            raise _duplicate_serial(data.serial_number) from None
        raise
    if new_id is None:  # a guard refused: nothing was inserted
        session.rollback()
        raise explain_reference(session, data.category_id, data.holder)
    session.commit()
    return get_asset(session, new_id)


def _check_current(session: Session, asset_id: int, version: int) -> Asset:
    """After a refused write: NotFoundError, VersionConflictError, or the asset."""
    asset = get_asset(session, asset_id)
    if asset.version != version:
        raise _version_conflict(asset, version)
    return asset


def update_asset(session: Session, asset_id: int, data: AssetUpdate) -> Asset:
    """One guarded UPDATE, with the version check in the same statement.

    The category or holder ``EXISTS`` guard is added only when that changes.
    """
    changes: dict[str, Any] = data.model_dump(exclude_unset=True, exclude={"version", "holder"})
    conditions: list[ColumnElement[bool]] = [
        Asset.id == asset_id,
        Asset.version == data.version,
        Asset.active(),
    ]
    if "category_id" in changes:
        conditions.append(active_exists(Category, changes["category_id"]))
    if data.holder is not None:
        changes |= {"holder_type": data.holder.type, "holder_id": data.holder.id}
        conditions.append(active_exists(HOLDER_MODELS[data.holder.type], data.holder.id))

    if not changes:  # nothing to write, but a stale version is still refused
        return _check_current(session, asset_id, data.version)

    stmt = (
        update(Asset)
        .where(*conditions)
        .values(**changes, version=Asset.version + 1, updated_at=func.current_timestamp())
        .execution_options(synchronize_session=False)
    )
    try:
        result = session.execute(stmt)
    except IntegrityError as exc:
        session.rollback()
        if is_unique_violation(exc):
            raise _duplicate_serial(changes["serial_number"]) from None
        raise
    if rowcount(result) == 0:
        session.rollback()
        _check_current(session, asset_id, data.version)
        raise explain_reference(session, changes.get("category_id"), data.holder)
    session.commit()
    return get_asset(session, asset_id)


def delete_asset(session: Session, asset_id: int, version: int) -> None:
    """``UPDATE assets SET deleted_at = …, version = version + 1
    WHERE id = ? AND version = ? AND deleted_at IS NULL``."""
    stmt = (
        update(Asset)
        .where(Asset.id == asset_id, Asset.version == version, Asset.active())
        .values(deleted_at=func.current_timestamp(), version=Asset.version + 1)
        .execution_options(synchronize_session=False)
    )
    if rowcount(session.execute(stmt)) == 1:
        session.commit()
        return
    session.rollback()
    asset = _check_current(session, asset_id, version)
    # The version matched when read again, so it changed and changed back: impossible,
    # as versions only grow. Report it as a conflict rather than pretend it worked.
    raise _version_conflict(asset, version)
