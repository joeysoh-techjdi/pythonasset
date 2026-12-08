# Asset Management (Python): plan

## 1. Goal

A CRUD app in Python for tracking company assets. It takes three mechanisms from [joeysoh-techjdi/asset-manager](https://github.com/joeysoh-techjdi/asset-manager), a NestJS app, and keeps them exactly:

1. **Soft delete.** Deleting a row only marks it deleted. Every read hides it. A deleted row's unique name can be used again.
2. **Guarded writes.** Each write that depends on another row checks that row in the same SQL statement as the write, so no other request can land between the check and the write. This covers optimistic locking on assets too.
3. **A polymorphic relation.** An asset is held by either a location or an employee, through one `holder_type` + `holder_id` pair.

Everything else (API shape, error format, web UI, tooling) follows Python and Flask conventions. It does not copy the NestJS app.

| Concern | Choice |
|---|---|
| Language | Python 3.12 or later (3.14.7 is installed; its SQLite 3.50.4 supports `RETURNING`) |
| Web | Flask 3.1: app factory, blueprints, Jinja2 templates, `flask` CLI commands |
| Validation | Pydantic 2 (2.12 or later) at the edges: request bodies, query strings, forms, JSON output |
| Database access | SQLAlchemy 2.1 (2.0 also works): typed declarative models, `select()` / `insert()` / `update()` |
| Database | SQLite, in Flask's `instance/` folder |
| Forms | Flask-WTF, used only for `CSRFProtect`. The forms themselves are validated by Pydantic |
| Production server | waitress (`waitress-serve`), because gunicorn does not run on Windows |
| Tooling | uv (`pyproject.toml`, `uv.lock`), pytest, ruff, mypy (with the `pydantic.mypy` plugin) |

The code in sections 4 and 5 was checked in a prototype on SQLAlchemy 2.1.10 and Pydantic 2.14.4. The SQL quoted below is the real output.

## 2. What the app does

- **Assets:** add, view, edit and delete. An asset has a serial number (unique, ignoring case, among assets that are not deleted), a category, a brand, an optional description, a holder, a version and timestamps.
- **Holders:** an asset is at a **location** or on loan to an **employee**.
- **Lists:** categories, employees and locations, each with an ID and a name. Five default categories are created with the database. Category and location names are unique, ignoring case, among rows that are not deleted. Employee names need not be unique.
- **Delete rules:** a category, employee or location cannot be deleted while an asset that is not deleted uses it.
- **Optimistic locking:** an asset's update and delete must send the `version` the client last saw. A stale version is refused.
- **Asset list:** sorts by ID, brand or category name (brand and category ignore case), in either direction, with pages.
- **Interfaces:** a JSON API under `/api`, and server-rendered web pages for assets and for the three lists.
- **CLI:** `flask init-db` creates the database. `flask seed` adds sample data.

## 3. Python conventions this plan follows

| Convention | Where |
|---|---|
| PEP 8 names everywhere: snake_case modules, functions, **table columns** and **JSON keys** | All |
| Flask application factory (`create_app(test_config=None)`), blueprints, configuration in the `instance/` folder and `FLASK_*` environment variables (`app.config.from_prefixed_env()`) | `__init__.py` |
| Flask CLI commands with Click (`init-db`, `seed`) rather than scripts | `db.py`, `seed.py` |
| Flask's `MethodView` + `register_api()` pattern: one class serves all three lists | `api/lists.py` |
| Post/Redirect/Get with `flash()` messages for the HTML forms. Jinja2 autoescaping (on by default) keeps user text from injecting HTML | `web/` |
| SQLAlchemy 2.0 typed declarative mapping, a `MetaData` naming convention, mixins (`SoftDeleteMixin`), `type_annotation_map` for UTC datetimes | `models.py` |
| SQLAlchemy's "generic foreign key" pattern for the polymorphic holder (section 4.2) | `models.py` |
| **EAFP** ("easier to ask forgiveness than permission"): duplicates are caught from the unique index (`IntegrityError`) instead of being checked first. That is shorter, and free of races | services |
| The service layer raises **domain exceptions** (`NotFoundError`, `VersionConflictError`, ...). Only the API and web layers turn them into HTTP responses | `errors.py` |
| Pydantic models at the boundaries. The ORM models never leave the service layer without passing through an output schema | `schemas.py` |
| Flask's pytest fixtures (`app`, `client`, `runner`), with a `src/` layout and `pyproject.toml` | `tests/` |

## 4. The three core mechanisms

### 4.1 Soft delete
- Every table has `deleted_at: Mapped[datetime | None]` from a `SoftDeleteMixin`, which also provides `Model.active()`, the SQL condition `deleted_at IS NULL`.
- **Reads:** every query the app serves adds `Model.active()`. The only reads without it are the ones that explain why a guarded write failed (section 4.3). They must see deleted rows to say "has been deleted". The filter is explicit, not a global ORM hook, so it is visible in every query and easy to test.
- **Deletes** are `UPDATE … SET deleted_at = CURRENT_TIMESTAMP`, never `DELETE`. Nothing restores a row yet.
- **Unique names come back:** the unique indexes are *partial*, `CREATE UNIQUE INDEX … WHERE deleted_at IS NULL`. A deleted asset's serial number, or a deleted category's name, can be used again.
- **Relations:** `Asset.category` loads only a category that is not deleted (the condition is in the relationship's join). The holder relations load deleted holders too, so an asset always shows its holder's name.

### 4.2 Polymorphic holder
`assets.holder_type` (`'employee'` or `'location'`, a CHECK constraint) says which table `assets.holder_id` points to. That is one "where is it, or who has it" pair instead of two nullable foreign keys with an "exactly one is set" rule. This is SQLAlchemy's documented *generic foreign key* pattern (`examples/generic_associations/generic_fk.py`). It is not mapper inheritance (`polymorphic_on`), which is a different feature.

- `Asset.employee` and `Asset.location` are view-only relationships. Their join includes the type: `and_(Asset.holder_type == 'employee', foreign(Asset.holder_id) == Employee.id)`. `foreign()` tells SQLAlchemy which side holds the reference, because there is no real foreign key.
- `Asset.holder` is a plain Python property that returns whichever of the two applies. `Employee` and `Location` both have `id`, `name` and a class-level `holder_type`, so the code can treat either one as "a holder" (duck typing).
- `Employee.assets` and `Location.assets` are the reverse view-only relationships, with the same typed join. The guarded delete uses them (section 4.3).
- `HOLDER_MODELS = {HolderType.EMPLOYEE: Employee, HolderType.LOCATION: Location}` maps a type to its model. Table names come from here, never from the request.
- In JSON, the holder is one object: input `"holder": {"type": "location", "id": 2}`, output `"holder": {"type": "location", "id": 2, "name": "HQ Floor 2"}`. Because the pair is one object, a client cannot send half of it.
- Location 3 and employee 3 are different holders. Every query compares `holder_type` as well as `holder_id`.
- **Cost:** the database cannot enforce `holder_id`. The guarded writes below keep it valid instead.

### 4.3 Guarded writes
Each write that depends on another row is **one statement** whose `WHERE` clause holds the check. SQLite runs one write at a time. So when a save and a delete that touch the same category or holder meet, whichever statement runs first wins, and the other one is refused. A check made *before* the write would leave a gap where a delete could land.

```python
def active_exists(model, id_):
    return exists().where(model.id == id_, model.active())
```

**Create an asset:** `INSERT … SELECT … WHERE EXISTS … RETURNING`.
```python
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
            active_exists(Category, data.category_id), active_exists(holder_model, data.holder.id)
        ),
    )
    .returning(Asset.id)
)
```
This produces `INSERT INTO assets (serial_number, …) SELECT ?, ?, … WHERE (EXISTS (SELECT * FROM categories WHERE categories.id = ? AND categories.deleted_at IS NULL)) AND (EXISTS (SELECT * FROM locations WHERE …)) RETURNING id`.
- No row returned: nothing was inserted. `explain_reference()` reads the category, then the holder, **including deleted rows**. It raises `InvalidReferenceError`: "Category 9 does not exist", "Category 'Keyboard' has been deleted", "Employee 'Pat Lee' has been deleted", and so on.
- `IntegrityError` with `sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE"`: the partial unique index refused the serial number. That raises `DuplicateError("Serial number 'SN-1' is already in use")`. This is EAFP: there is no check before the insert.

**Update an asset:** one guarded `UPDATE`, with the version check in the same statement.
```python
changes = data.model_dump(exclude_unset=True, exclude={"version", "holder"})
conditions = [Asset.id == asset_id, Asset.version == data.version, Asset.active()]
if "category_id" in changes:
    conditions.append(active_exists(Category, changes["category_id"]))
if data.holder is not None:
    changes |= {"holder_type": data.holder.type, "holder_id": data.holder.id}
    conditions.append(active_exists(HOLDER_MODELS[data.holder.type], data.holder.id))
stmt = (
    update(Asset)
    .where(*conditions)
    .values(**changes, version=Asset.version + 1, updated_at=func.current_timestamp())
    .execution_options(synchronize_session=False)
)
```
- If `rowcount == 0`, the service re-reads the asset to say why. Missing or deleted raises `NotFoundError`. Another version raises `VersionConflictError(current_version=…)`. Otherwise it is an invalid reference (as for create).
- No changes sent: return the asset, but still raise `VersionConflictError` if the version is stale.
- SQLAlchemy's built-in `version_id_col` is not used. It works only through the ORM's own flush, which cannot carry the `EXISTS` guards.

**Delete an asset:** `UPDATE assets SET deleted_at = …, version = version + 1 WHERE id = ? AND version = ? AND deleted_at IS NULL`. If no row changes: `NotFoundError` or `VersionConflictError`.

**Delete a category, employee or location:** one generic function for all three, using the reverse relationship:
```python
stmt = (
    update(model)
    .where(model.id == item_id, model.active(), ~model.assets.any(Asset.active()))
    .values(deleted_at=func.current_timestamp())
    .execution_options(synchronize_session=False)
)
```
For an employee, the prototype printed `UPDATE employees SET deleted_at=CURRENT_TIMESTAMP WHERE employees.id = ? AND employees.deleted_at IS NULL AND NOT (EXISTS (SELECT 1 FROM assets WHERE assets.holder_type = ? AND assets.holder_id = employees.id AND assets.deleted_at IS NULL))`. The same call on `Category` checks `assets.category_id`. If no row changes: `NotFoundError` if the row is missing or deleted. Otherwise count its active assets and raise `InUseError("Employee 'Daniel Tan' still has 2 assets. Move or delete them first.")`.

**Rename a list item:** `UPDATE … SET name = ? WHERE id = ? AND deleted_at IS NULL`. Zero rows raises `NotFoundError`. A unique-index `IntegrityError` raises `DuplicateError`.

**Session rule:** call `session.commit()` (or `rollback()`) right after each guarded statement, before any re-read. The guarded statements bypass the ORM identity map. Committing expires the loaded objects (`expire_on_commit=True`, the default), so the re-read sees the new row. It also keeps SQLite's write lock short.

**Another database later:** on PostgreSQL, row locks (`select(...).with_for_update()`) inside a transaction would be the usual alternative. The guarded statements work there too.

## 5. Data model (`models.py`)

Tables `categories`, `employees`, `locations` and `assets` all have snake_case columns and an `id` primary key.

```python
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

    def process_bind_param(self, value, dialect):
        return value.astimezone(UTC).replace(tzinfo=None) if value else value

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value else value


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: UTCDateTime}


class HolderType(StrEnum):
    EMPLOYEE = "employee"
    LOCATION = "location"


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(default=None)

    @classmethod
    def active(cls) -> ColumnElement[bool]:
        return cls.deleted_at.is_(None)


class Category(SoftDeleteMixin, Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50, collation="NOCASE"))
    assets: Mapped[list["Asset"]] = relationship(viewonly=True)


class Employee(SoftDeleteMixin, Base):
    __tablename__ = "employees"
    holder_type: ClassVar[HolderType] = HolderType.EMPLOYEE
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))  # not unique
    assets: Mapped[list["Asset"]] = relationship(
        primaryjoin="and_(Asset.holder_type == 'employee', foreign(Asset.holder_id) == Employee.id)",
        viewonly=True,
    )


class Location(SoftDeleteMixin, Base):  # the same, with 'location'
    __tablename__ = "locations"
    holder_type: ClassVar[HolderType] = HolderType.LOCATION
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100, collation="NOCASE"))
    assets: Mapped[list["Asset"]] = relationship(
        primaryjoin="and_(Asset.holder_type == 'location', foreign(Asset.holder_id) == Location.id)",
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
            values_callable=lambda e: [m.value for m in e],
        )
    )  # stores 'employee', not 'EMPLOYEE'
    holder_id: Mapped[int]
    version: Mapped[int] = mapped_column(server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())

    category: Mapped[Category | None] = relationship(
        primaryjoin="and_(Asset.category_id == Category.id, Category.deleted_at.is_(None))",
        lazy="joined",
        viewonly=True,
    )
    employee: Mapped[Employee | None] = relationship(
        primaryjoin="and_(Asset.holder_type == 'employee', foreign(Asset.holder_id) == Employee.id)",
        lazy="joined",
        viewonly=True,
    )
    location: Mapped[Location | None] = relationship(
        primaryjoin="and_(Asset.holder_type == 'location', foreign(Asset.holder_id) == Location.id)",
        lazy="joined",
        viewonly=True,
    )

    @property
    def holder(self) -> Employee | Location | None:
        return self.employee if self.holder_type is HolderType.EMPLOYEE else self.location


HOLDER_MODELS: dict[HolderType, type[Employee] | type[Location]] = {
    HolderType.EMPLOYEE: Employee,
    HolderType.LOCATION: Location,
}

Index("uq_categories_name_active", Category.name, unique=True, sqlite_where=Category.active())
Index("uq_locations_name_active", Location.name, unique=True, sqlite_where=Location.active())
Index(
    "uq_assets_serial_number_active", Asset.serial_number, unique=True, sqlite_where=Asset.active()
)
Index("ix_assets_holder", Asset.holder_type, Asset.holder_id)
```
- The generated DDL includes `CONSTRAINT pk_assets PRIMARY KEY (id)`, `CONSTRAINT fk_assets_category_id_categories FOREIGN KEY(category_id) REFERENCES categories (id)`, `CONSTRAINT ck_assets_holder_type CHECK (holder_type IN ('employee', 'location'))` and `CREATE UNIQUE INDEX uq_assets_serial_number_active ON assets (serial_number) WHERE deleted_at IS NULL`.
- **Case:** `COLLATE NOCASE` makes the unique indexes, `=` comparisons and `ORDER BY` ignore case (A to Z only). Text is stored as typed, only trimmed.
- **Foreign keys:** `PRAGMA foreign_keys = ON` runs on every connection through an engine `connect` event, so `category_id` is enforced. The holder cannot have a foreign key; the guards in section 4.3 keep it valid.
- **Defaults:** `init_db()` adds Laptop, Desktop, Monitor, Phone and Printer when the `categories` table is empty, counting deleted rows. Deleting every category does not bring them back.

## 6. Validation (`schemas.py`)

```python
Name50 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Name100 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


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


class AssetUpdate(InputModel):  # every field optional except version
    serial_number: Name100 | None = None
    category_id: PositiveInt | None = None
    brand: Name100 | None = None
    description: Description | None = None
    holder: HolderRef | None = None
    version: PositiveInt
    # + blank_to_none for description, and:

    @model_validator(mode="after")
    def no_null_for_required(self) -> Self:
        nulls = sorted(
            f for f in self.model_fields_set if f != "description" and getattr(self, f) is None
        )
        if nulls:
            raise ValueError(f"{', '.join(nulls)} cannot be null")
        return self


class CategoryIn(InputModel):
    name: Name50  # used for create and rename


class EmployeeIn(InputModel):
    name: Name100


class LocationIn(InputModel):
    name: Name100


class AssetListQuery(InputModel):
    sort: Literal["id", "brand", "category"] = "id"
    order: Literal["asc", "desc"] = "asc"
    page: PositiveInt = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20
```
- Pydantic's normal (lax) mode is used, so `"3"` becomes `3`, as is usual for query strings and forms. Whitespace is stripped before the length checks, so `"   "` is refused as too short. A blank description becomes `None`.
- A PATCH reads only what was sent: `model_dump(exclude_unset=True)`. An explicit `null` is refused for every field except `description`, which it clears.
- **Output models** use `ConfigDict(from_attributes=True)`:
  - `ListItemOut(id, name)`, `CategoryOut(id, name)`.
  - `HolderOut(type, id, name)`, where `type` reads the model's class-level `holder_type` through `Field(validation_alias="holder_type")`.
  - `AssetOut(id, serial_number, category_id, category, brand, description, holder, version, created_at, updated_at)`.
  - `Page[T](items, total, page, page_size)` (a generic model).

  `deleted_at` is never in an output model. Datetimes serialize as ISO 8601 in UTC (`2026-12-08T04:16:46Z`).

Example asset:
```json
{"id": 2, "serial_number": "SN-2", "category_id": 2, "category": {"id": 2, "name": "Monitor"},
 "brand": "Acme", "description": null,
 "holder": {"type": "employee", "id": 1, "name": "Grace Okafor"},
 "version": 1, "created_at": "2026-12-08T04:16:46Z", "updated_at": "2026-12-08T04:16:46Z"}
```

## 7. Errors (`errors.py`)

The services raise domain exceptions. They know nothing about HTTP status codes in the API sense; the status is a class attribute that the edges read.

```python
class AppError(Exception):
    status_code: ClassVar[int] = 400
    code: ClassVar[str] = "bad_request"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message, self.details = message, details


class NotFoundError(AppError):
    status_code, code = 404, "not_found"


class DuplicateError(AppError):
    status_code, code = 409, "duplicate"


class InUseError(AppError):
    status_code, code = 409, "in_use"


class VersionConflictError(AppError):
    status_code, code = 409, "version_conflict"  # details: current_version


class InvalidReferenceError(AppError):
    status_code, code = 422, "invalid_reference"
```
- **API:** `{"code": "version_conflict", "message": "Asset 1 has changed since you loaded it (you sent version 1; it is now at version 2).", "current_version": 2}`.
- **Pydantic `ValidationError`:** 422 `{"code": "validation_error", "message": "Invalid request", "errors": exc.errors(include_url=False)}`.
- **Werkzeug `HTTPException` under `/api`** (bad JSON, 404, 405, 413): `{"code": "<name in snake_case>", "message": e.description}` with its own status. Pages outside `/api` keep Flask's HTML error pages.
- **Web pages:** they catch `AppError` and `ValidationError`, re-render the form with the messages (field errors placed by `loc[0]`) and answer 422 or 409.
- A small `plural(n, "asset")` helper builds "1 asset" and "2 assets" for messages.

## 8. JSON API (`api/`)

One `api` blueprint at `/api`, so `CSRFProtect` can exempt it: a JSON request cannot be sent cross-site without CORS. IDs use Flask's `<int:…>` converter, so an ID that is not a number is a 404, which is Flask's normal behaviour.

| Method | Path | Body / query | Success | Errors |
|---|---|---|---|---|
| GET | `/api/{categories,employees,locations}/` | | 200 `[ListItemOut]`, by name | |
| POST | same | `{"name"}` | 201 `ListItemOut` | 422, 409 duplicate (categories and locations) |
| GET | `/api/{list}/<int:item_id>` | | 200 | 404 |
| PATCH | same | `{"name"}` | 200 | 404, 409 duplicate, 422 |
| DELETE | same | | 204 | 404, 409 in use |
| GET | `/api/assets/` | `?sort=&order=&page=&page_size=` | 200 `Page[AssetOut]` | 422 |
| POST | `/api/assets/` | `AssetCreate` | 201 `AssetOut` | 409 duplicate serial, 422 invalid or invalid reference |
| GET | `/api/assets/<int:asset_id>` | | 200 | 404 |
| PATCH | same | `AssetUpdate` (with `version`) | 200, version + 1 | 404, 409 duplicate or version conflict, 422 |
| DELETE | same | `?version=N` (required) | 204 | 404, 409 version conflict, 422 missing version |

- **The three lists** share one implementation. Two `MethodView` classes (`GroupAPI` for list and create, `ItemAPI` for get, rename and delete) are registered three times by `register_api(bp, spec)`, using a registry: `LISTS = {"categories": ListSpec(Category, CategoryIn, "Category"), "employees": …, "locations": …}`. The same registry drives the admin pages.
- **Sorting** (`services/assets.py: list_assets`):
  - `id` sorts by `Asset.id`. `brand` sorts by `Asset.brand` (a NOCASE column). `category` uses `outerjoin(Asset.category)` + `contains_eager(Asset.category)` and sorts by `collate(Category.name, "NOCASE")`.
  - Ties always fall back to `Asset.id`, so pages never overlap.
  - `total` is a `count()` of active assets. Pages use `limit`/`offset`, and a page past the end has `items: []`.
- **Body parsing:** `Model.model_validate(request.get_json())`. Flask answers 400 for malformed JSON and 415 when the content type is not JSON. Query strings: `AssetListQuery.model_validate(request.args.to_dict())`.

## 9. Web pages (`web/`, Jinja2)

Server-rendered pages that call the same service functions as the API. There is no JavaScript framework, only an inline `confirm()` on delete buttons and `static/autocomplete.js` for the brand field.

- **`/`, the asset table:** columns ID, Serial number, Category, Brand, Held by ("Daniel Tan (on loan)" for an employee) and Description. The Category and Brand headers are links that cycle A to Z, Z to A, then ID order (`?sort=brand&order=desc`). Under the table are pages with First, Previous, Next and Last links, and 10 or 20 rows per page. When the table is empty it says "No assets yet."
- **`/assets/new` and `/assets/<id>/edit`:** one form template with these fields:
  - serial number;
  - category (`<select>`);
  - brand, with suggestions from a `<datalist>` filled from `BRANDS` (the brand list from the source's `public/brands.js`, moved to `brands.py`) and the brands of active assets. `ranked_brands()` lists them best match first: the most used, then A to Z. `static/autocomplete.js` fills in the best match as the user types ("le" shows "Le|novo", with "novo" selected). A brand equal to the typed text wins, so "hp" stays HP even when HPE is used more. Without JavaScript the `<datalist>` still suggests;
  - "Held by", a `<select>` with two `<optgroup>`s, Locations and "Employees (on loan)", whose values look like `location:2`;
  - description;
  - a hidden `version` field.

  The form is parsed into `AssetCreate` / `AssetUpdate`. On success: `flash()` and redirect to the table (Post/Redirect/Get). On error: re-render with the messages beside the fields, and the typed values kept. A version conflict says "Someone else changed this asset after you opened it" and links to reload the latest version.
- **`POST /assets/<id>/delete`:** a form with a hidden `version` and `onsubmit="return confirm('Delete asset SN-1?')"`. A conflict or "not found" is flashed as an error, and the page redirects back to the table, on the same page and sort.
- **`/admin/<list>`, for categories, employees and locations:** tabs, a table with ID and name, an inline "Add" form, a rename page and a delete button. An `InUseError` is flashed: "Category 'Laptop' is used by 2 assets. Move or delete them first."
- **`base.html`:** navigation, flashed messages and `static/styles.css`. Start from the source's `styles.css` (system fonts, zebra rows, dark-scheme support) and trim what the JavaScript dialogs needed.
- **CSRF:** every form includes `{{ csrf_token() }}` from Flask-WTF's `CSRFProtect`. Tests set `WTF_CSRF_ENABLED=False`. `SECRET_KEY` (also needed for `flash()`) comes from `FLASK_SECRET_KEY` or `instance/config.py`. A built-in `"dev"` value is only for development.

## 10. Configuration, database and CLI

- **`create_app(test_config=None)`:**
  - Defaults: `SECRET_KEY="dev"`, `DATABASE=<instance_path>/assets.sqlite`.
  - Then `app.config.from_pyfile("config.py", silent=True)` and `app.config.from_prefixed_env()`, or `test_config` when one is given.
  - Then it creates the instance folder, registers the `api` and `web` blueprints, the error handlers, CSRF protection and the CLI commands.
- **`db.py`:**
  - The engine is `create_engine(f"sqlite:///{path}", connect_args={"timeout": 5})`. The busy timeout lets one thread's write wait for another's. A `connect` event runs `PRAGMA foreign_keys = ON`.
  - `get_session()` keeps one `Session` per request in `g`, and `teardown_appcontext` closes it. This is the Flask tutorial's `get_db()` pattern, with SQLAlchemy. Plain SQLAlchemy is enough; Flask-SQLAlchemy is not needed.
  - Keep the `sqlite3` driver's default transaction handling. A plain `SELECT` then holds no lasting lock, and each guarded statement + `commit()` is one short write. The race tests rely on this.
- **`flask --app assetapp init-db`:** `Base.metadata.create_all()` + the default categories. It is safe to run twice. Schema changes later would move to Alembic (section 15).
- **`flask --app assetapp seed [--assets 100] [--random-seed N]`:**
  - It adds about 10 locations and 20 employees if they are missing, then N assets through `services.assets.create_asset`, so the guards and unique index apply. A duplicate serial number is retried with a new one.
  - About a third of the assets are on loan. Each asset gets a brand and model that fit its category. `--random-seed` gives repeatable data (`random.Random(seed)`).
  - It prints what it added.
- **Run:**
  - Development: `uv run flask --app assetapp run --debug` (http://127.0.0.1:5000).
  - Production-style: `uv run waitress-serve --listen=127.0.0.1:8000 --call assetapp:create_app`. Listen on localhost only: there is no sign-in.

## 11. Project structure
```
e:\proj\pythonasset
├─ pyproject.toml            # uv project; ruff, mypy (pydantic plugin), pytest settings
├─ uv.lock
├─ README.md
├─ plan.md
├─ .gitignore                # .venv/, __pycache__/, *_cache/, instance/, *.sqlite
├─ instance/                 # created at runtime: assets.sqlite, optional config.py (git-ignored)
├─ src/assetapp/
│  ├─ __init__.py            # create_app()
│  ├─ db.py                  # engine, get_session(), init_db(), init-db command
│  ├─ models.py              # Base, mixins, Category, Employee, Location, Asset, HOLDER_MODELS
│  ├─ schemas.py             # Pydantic input and output models
│  ├─ errors.py              # AppError hierarchy, plural()
│  ├─ brands.py              # BRANDS, ranked_brands() for the brand <datalist>
│  ├─ seed.py                # seed command
│  ├─ services/
│  │  ├─ guards.py           # active_exists(), explain_reference()
│  │  ├─ lists.py            # ListSpec, LISTS; list/get/create/rename/delete for the three lists
│  │  └─ assets.py           # list_assets, brand_usage, get_asset, create_asset, update_asset, delete_asset
│  ├─ api/
│  │  ├─ __init__.py         # blueprint "/api", JSON error handlers
│  │  ├─ lists.py            # GroupAPI, ItemAPI, register_api()
│  │  └─ assets.py
│  ├─ web/
│  │  ├─ __init__.py         # blueprint "/", form parsing helpers
│  │  ├─ assets.py
│  │  └─ admin.py
│  ├─ templates/             # base.html, assets/{list,form}.html, admin/{list,form}.html
│  └─ static/                # styles.css, autocomplete.js (brand completion)
└─ tests/
   ├─ conftest.py            # app, client, runner, session, sql_log, run_before
   ├─ test_models.py         # schema: names, partial unique indexes, CHECK, foreign key
   ├─ test_soft_delete.py
   ├─ test_holder.py         # the polymorphic relation
   ├─ test_guards.py         # SQL shape + race tests
   ├─ test_api_lists.py
   ├─ test_api_assets.py
   ├─ test_web.py
   └─ test_seed.py
```

## 12. Implementation steps

Each step ends with `uv run pytest` passing.

1. **Scaffold:**
   ```powershell
   uv init --package --name assetapp --python 3.14
   uv add "flask>=3.1" "flask-wtf>=1.2" "pydantic>=2.12" "sqlalchemy>=2.1" waitress
   uv add --dev pytest pytest-cov ruff mypy
   ```
   Write `.gitignore`, and configure `[tool.ruff]`, `[tool.mypy] plugins = ["pydantic.mypy"]` and `[tool.pytest.ini_options]`.
2. **Models and database:** `models.py`, `db.py`, `init-db`, the minimal `create_app`. Tests: `test_models.py`.
3. **Schemas and errors:** `schemas.py`, `errors.py`.
4. **The three lists:** `services/lists.py` (EAFP create and rename, guarded delete with `model.assets.any(...)`) + `api/lists.py`. Tests: `test_api_lists.py`, `test_soft_delete.py`.
5. **Assets:** `services/guards.py`, `services/assets.py` (guarded create, update and delete, `list_assets`) + `api/assets.py`. Tests: `test_api_assets.py`, `test_holder.py`, `test_guards.py`.
6. **Web pages:** `web/`, templates, styles, CSRF. Tests: `test_web.py`.
7. **Seed command.** Tests: `test_seed.py`.
8. **Polish:** ruff, mypy, README with the commands.

## 13. Tests

**Fixtures** (`conftest.py`, in the shape of Flask's testing docs):
- `app` = `create_app({"TESTING": True, "DATABASE": tmp_path / "test.sqlite", "WTF_CSRF_ENABLED": False})` + `init_db()`. Each test gets a new database file. Use a file, not `:memory:`: the race tests need a second connection.
- `client`, `runner` and `session`.
- `sql_log` records statements with the engine's `before_cursor_execute` event.
- `run_before(prefix, action)`, a context manager: the first time a statement starting with `prefix` (`"INSERT INTO assets"`, `"UPDATE assets"`) is about to run, it calls `action()`. The action deletes the category or holder **through a second session**, which is a separate connection that commits. That puts a competing delete exactly in the gap a check-then-write implementation would have.

**What to cover:**
- **Soft delete** (`test_soft_delete.py`): a deleted row is hidden from list, get, rename and delete (404), but stays in the table with `deleted_at` set. A deleted asset's serial number and a deleted category's or location's name can be used again. A deleted category is not loaded as an asset's `category`.
- **Polymorphic holder** (`test_holder.py`):
  - Create at a location, lend to an employee and bring back. The output has `holder.type`, `holder.id` and `holder.name`.
  - Employee 3 and location 3 are told apart, in reads and in the delete guard. Renaming a holder changes `holder.name`.
  - An unknown holder type or a missing `holder.id` gives 422. An unknown or deleted holder gives 422 `invalid_reference` with the name.
- **Guards** (`test_guards.py`):
  - SQL shape: a create is **one** `INSERT … SELECT … WHERE EXISTS … RETURNING`, with no SELECT on `categories`, `employees` or `locations` before it. An update adds the category or holder `EXISTS` only when that changes. Every delete is one `UPDATE … NOT EXISTS`.
  - Races, with `run_before`:
    - An employee or category deleted just before the INSERT: 422 "… has been deleted", and no row is created.
    - A holder or category deleted just before the UPDATE: 422, and the row is unchanged, still at version 1.
    - These tests must **fail** against an implementation that checks before it writes.
  - A list item in use: 409 with the count ("1 asset" / "2 assets"). It is deleted once its assets are moved or deleted.
- **Optimistic locking:** a stale PATCH or DELETE gives 409 with `current_version`, and nothing changes. A correct version bumps it by one. An empty PATCH with a stale version still gives 409.
- **Validation:**
  - Text is trimmed, and only spaces count as empty. Lengths count the trimmed text. A blank description becomes `null`.
  - Unknown keys give 422. `null` for a required field on PATCH gives 422. `description: null` clears it.
  - A name, location or serial number in other capitals is a duplicate (409). A row may change the case of its own name.
- **Listing:** sorting by brand and category both ways ignores case, with ties in ID order. Pages give `total`, a short last page and an empty page past the end. A bad `sort`, `order`, `page` or `page_size` gives 422.
- **Web pages** (`test_web.py`):
  - Pages render, and user text is escaped (`<b>` shows as text).
  - Add, edit and delete follow Post/Redirect/Get with a flash message. Errors re-render with 422 and keep the values.
  - The version-conflict message appears. The admin delete-in-use message is flashed.
  - With CSRF enabled, a POST without a token is refused.
- **Seed:** `runner.invoke(args=["seed", "--assets", "20", "--random-seed", "1"])` adds 20 assets, the holders exist, and running it twice with the same seed gives the same data shape.

## 14. Verification
1. `uv run ruff check`, `uv run ruff format --check`, `uv run mypy src` and `uv run pytest --cov=assetapp` are clean.
2. Run `uv run flask --app assetapp init-db`, then `uv run flask --app assetapp seed`, then `uv run flask --app assetapp run --debug`, and check:
   - The table pages and sorts.
   - Add an asset, then a duplicate serial number (an error by the field).
   - Edit in two tabs: the second save shows the version-conflict message.
   - Lend an asset to an employee ("(on loan)").
   - Delete a category that is in use (flash error). Delete its assets, then the category.
3. API smoke test (PowerShell):
   ```powershell
   $h = @{ "Content-Type" = "application/json" }
   irm -Method Post http://127.0.0.1:5000/api/locations/ -Headers $h -Body '{"name":"HQ Floor 2"}'     # id 1
   irm -Method Post http://127.0.0.1:5000/api/employees/ -Headers $h -Body '{"name":"Daniel Tan"}'     # id 1
   irm -Method Post http://127.0.0.1:5000/api/assets/ -Headers $h -Body '{"serial_number":"SN-100","category_id":1,"brand":"Apple","holder":{"type":"location","id":1}}'
   irm -Method Delete http://127.0.0.1:5000/api/locations/1                      # 409 in_use
   irm -Method Patch http://127.0.0.1:5000/api/assets/1 -Headers $h -Body '{"holder":{"type":"employee","id":1},"version":1}'   # version 2
   irm -Method Patch http://127.0.0.1:5000/api/assets/1 -Headers $h -Body '{"brand":"HP","version":1}'   # 409 version_conflict, current_version 2
   irm -Method Delete http://127.0.0.1:5000/api/employees/1                      # 409 in_use
   irm -Method Delete "http://127.0.0.1:5000/api/assets/1?version=2"             # 204
   irm -Method Delete http://127.0.0.1:5000/api/employees/1                      # 204
   ```
   `irm` reports the expected 409s as errors; the error text shows the JSON body. This assumes a new database, with no seed run before it. If you ran the seed in step 2, run `init-db` on a fresh `DATABASE` first, or adjust the IDs.

## 15. Later, or out of scope
- **OpenAPI / Swagger UI:** the schemas are already Pydantic, so `flask-openapi3` or `spectree` could add docs later without rewriting the models.
- **Alembic migrations,** once the schema changes after real data exists (use `render_as_batch=True` for SQLite).
- Authentication.
- Restoring or listing deleted rows, loan history and audit history.
- Search and filters.
- Optimistic locking for the three lists.
- PostgreSQL. The guarded statements carry over. Row locks would be the alternative there.
