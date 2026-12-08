"""Helpers for guarded writes.

A guarded write is one statement whose WHERE clause holds the check, so no
other request can land between the check and the write. When it changes no
row, the functions here read the rows again (deleted ones included) to say why.
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult, Exists, Result, exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from assetapp.errors import InvalidReferenceError
from assetapp.models import HOLDER_MODELS, Category, ListModel
from assetapp.schemas import HolderRef


def active_exists(model: type[ListModel], id_: int) -> Exists:
    """``EXISTS (SELECT * FROM <table> WHERE id = ? AND deleted_at IS NULL)``."""
    return exists().where(model.id == id_, model.active())


def rowcount(result: Result[Any]) -> int:
    """How many rows an UPDATE changed. ``Session.execute`` types its result as
    a plain ``Result``; for an UPDATE it is a ``CursorResult``."""
    return cast(CursorResult[Any], result).rowcount


def is_unique_violation(exc: IntegrityError) -> bool:
    """Whether a unique index refused the write."""
    return getattr(exc.orig, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE"


def _problem(session: Session, model: type[ListModel], id_: int) -> str | None:
    label = model.__name__
    row = cast(ListModel | None, session.get(model, id_, populate_existing=True))
    if row is None:
        return f"{label} {id_} does not exist"
    if row.deleted_at is not None:
        return f"{label} '{row.name}' has been deleted"
    return None


def explain_reference(
    session: Session, category_id: int | None, holder: HolderRef | None
) -> InvalidReferenceError:
    """The error for a guarded write that found no category or holder.

    Reads the category, then the holder, including deleted rows. Call it after
    ``rollback()``, so the reads see the latest committed rows.
    """
    if category_id is not None:
        problem = _problem(session, Category, category_id)
        if problem:
            return InvalidReferenceError(problem, field="category_id")
    if holder is not None:
        problem = _problem(session, HOLDER_MODELS[holder.type], holder.id)
        if problem:
            return InvalidReferenceError(problem, field="holder")
    # Both exist now: one was created just after the write looked for it.
    return InvalidReferenceError("The category or holder changed while saving. Try again.")
