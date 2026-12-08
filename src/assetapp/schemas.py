"""Pydantic models for the edges: request bodies, query strings, forms and output.

Lax mode is used, so ``"3"`` becomes ``3``, as usual for query strings and
forms. Whitespace is stripped before the length checks, so ``"   "`` is too
short. ORM objects never leave the service layer without passing through one
of the output models below.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from assetapp.models import HolderType

Name50 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Name100 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


# ----------------------------------------------------------------------- input


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown keys are refused, which catches typos


class HolderRef(InputModel):
    type: HolderType
    id: PositiveInt


class AssetCreate(InputModel):
    serial_number: Name100
    category_id: PositiveInt
    brand: Name100
    description: Description | None = None
    holder: HolderRef

    @field_validator("description")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        return v or None


class AssetUpdate(InputModel):
    """A PATCH: every field is optional except ``version``.

    Only the fields that were sent are applied (``exclude_unset``). ``null``
    clears ``description`` and is refused for every other field.
    """

    serial_number: Name100 | None = None
    category_id: PositiveInt | None = None
    brand: Name100 | None = None
    description: Description | None = None
    holder: HolderRef | None = None
    version: PositiveInt

    @field_validator("description")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        return v or None

    @model_validator(mode="after")
    def no_null_for_required(self) -> Self:
        nulls = sorted(
            f for f in self.model_fields_set if f != "description" and getattr(self, f) is None
        )
        if nulls:
            raise ValueError(f"{', '.join(nulls)} cannot be null")
        return self


class CategoryIn(InputModel):
    """Create or rename a category."""

    name: Name50


class EmployeeIn(InputModel):
    name: Name100


class LocationIn(InputModel):
    name: Name100


class AssetListQuery(InputModel):
    sort: Literal["id", "brand", "category"] = "id"
    order: Literal["asc", "desc"] = "asc"
    page: PositiveInt = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20


class VersionQuery(InputModel):
    """``?version=N``, required to delete an asset."""

    version: PositiveInt


# ---------------------------------------------------------------------- output


class OutputModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ListItemOut(OutputModel):
    id: int
    name: str


class CategoryOut(OutputModel):
    id: int
    name: str


class HolderOut(OutputModel):
    # Read from the model's class-level ``holder_type``; written as "type".
    type: HolderType = Field(validation_alias="holder_type")
    id: int
    name: str


class AssetOut(OutputModel):
    id: int
    serial_number: str
    category_id: int
    category: CategoryOut | None
    brand: str
    description: str | None
    holder: HolderOut | None
    version: int
    created_at: datetime
    updated_at: datetime


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
