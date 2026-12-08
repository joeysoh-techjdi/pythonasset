"""Database tables: SQLAlchemy 2.0 typed declarative models.

Every table is soft-deleted (``SoftDeleteMixin``). An asset's holder is a
polymorphic "generic foreign key": ``holder_type`` says which table
``holder_id`` points to (see plan.md, section 4.2).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Dialect,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    String,
    TypeDecorator,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class UTCDateTime(TypeDecorator[datetime]):
    """SQLite has no time zones: store naive UTC, return aware UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.astimezone(UTC).replace(tzinfo=None) if value else value

    def process_result_value(self, value: Any | None, dialect: Dialect) -> datetime | None:
        return value.replace(tzinfo=UTC) if value else value


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {datetime: UTCDateTime}


class HolderType(StrEnum):
    EMPLOYEE = "employee"
    LOCATION = "location"


class SoftDeleteMixin:
    """A row is deleted by setting ``deleted_at``; it is never removed."""

    deleted_at: Mapped[datetime | None] = mapped_column(default=None)

    @classmethod
    def active(cls) -> ColumnElement[bool]:
        """The SQL condition for "not deleted": ``deleted_at IS NULL``."""
        return cls.deleted_at.is_(None)


class Category(SoftDeleteMixin, Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50, collation="NOCASE"))

    assets: Mapped[list[Asset]] = relationship(viewonly=True)


class Employee(SoftDeleteMixin, Base):
    __tablename__ = "employees"
    holder_type: ClassVar[HolderType] = HolderType.EMPLOYEE

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))  # not unique

    assets: Mapped[list[Asset]] = relationship(
        primaryjoin="and_(Asset.holder_type == 'employee', "
        "foreign(Asset.holder_id) == Employee.id)",
        viewonly=True,
    )


class Location(SoftDeleteMixin, Base):
    __tablename__ = "locations"
    holder_type: ClassVar[HolderType] = HolderType.LOCATION

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100, collation="NOCASE"))

    assets: Mapped[list[Asset]] = relationship(
        primaryjoin="and_(Asset.holder_type == 'location', "
        "foreign(Asset.holder_id) == Location.id)",
        viewonly=True,
    )


class Asset(SoftDeleteMixin, Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    serial_number: Mapped[str] = mapped_column(String(100, collation="NOCASE"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    brand: Mapped[str] = mapped_column(String(100, collation="NOCASE"))
    description: Mapped[str | None] = mapped_column(String(500))
    holder_type: Mapped[HolderType] = mapped_column(
        Enum(
            HolderType,
            native_enum=False,
            create_constraint=True,
            name="holder_type",
            length=8,
            values_callable=lambda e: [m.value for m in e],  # stores 'employee', not 'EMPLOYEE'
        )
    )
    holder_id: Mapped[int]
    version: Mapped[int] = mapped_column(server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())

    # Only a category that is not deleted is loaded.
    category: Mapped[Category | None] = relationship(
        primaryjoin="and_(Asset.category_id == Category.id, Category.deleted_at.is_(None))",
        lazy="joined",
        viewonly=True,
    )
    # Holders are loaded even when deleted, so an asset always shows its holder's name.
    employee: Mapped[Employee | None] = relationship(
        primaryjoin="and_(Asset.holder_type == 'employee', "
        "foreign(Asset.holder_id) == Employee.id)",
        lazy="joined",
        viewonly=True,
    )
    location: Mapped[Location | None] = relationship(
        primaryjoin="and_(Asset.holder_type == 'location', "
        "foreign(Asset.holder_id) == Location.id)",
        lazy="joined",
        viewonly=True,
    )

    @property
    def holder(self) -> Employee | Location | None:
        return self.employee if self.holder_type is HolderType.EMPLOYEE else self.location


type ListModel = Category | Employee | Location
type HolderModel = Employee | Location

HOLDER_MODELS: dict[HolderType, type[Employee] | type[Location]] = {
    HolderType.EMPLOYEE: Employee,
    HolderType.LOCATION: Location,
}

# Partial unique indexes: a deleted row's name can be used again.
Index("uq_categories_name_active", Category.name, unique=True, sqlite_where=Category.active())
Index("uq_locations_name_active", Location.name, unique=True, sqlite_where=Location.active())
Index(
    "uq_assets_serial_number_active",
    Asset.serial_number,
    unique=True,
    sqlite_where=Asset.active(),
)
Index("ix_assets_holder", Asset.holder_type, Asset.holder_id)
