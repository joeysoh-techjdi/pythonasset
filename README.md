# Asset Management (Python)

A CRUD app for tracking company assets: Flask 3.1, SQLAlchemy 2.1, Pydantic 2
and SQLite. It keeps three mechanisms from the NestJS app
[asset-manager](https://github.com/joeysoh-techjdi/asset-manager):

1. **Soft delete.** Deleting a row only sets `deleted_at`. Every read hides
   it, and a deleted row's unique name can be used again (partial unique
   indexes, `WHERE deleted_at IS NULL`).
2. **Guarded writes.** Each write that depends on another row checks that row
   in the same SQL statement, so nothing can land between the check and the
   write. Optimistic locking on assets (`version`) works the same way.
3. **A polymorphic holder.** An asset is at a location or on loan to an
   employee, through one `holder_type` + `holder_id` pair.

The design and its reasons are in [plan.md](plan.md).

## Setup

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```powershell
uv sync
uv run flask --app assetapp init-db              # tables + 5 default categories; safe to run twice
uv run flask --app assetapp seed                 # sample data: --assets 100 --random-seed N
uv run flask --app assetapp run --debug          # http://127.0.0.1:5000
```

Production-style, with waitress (gunicorn does not run on Windows). Listen on
localhost only: there is no sign-in.

```powershell
$env:FLASK_SECRET_KEY = "<a long random string>"
uv run waitress-serve --listen=127.0.0.1:8000 --call assetapp:create_app
```

## Configuration

Settings come from, in order: the defaults, `config.py` in the instance
folder, then `FLASK_*` environment variables (`app.config.from_prefixed_env()`).

| Setting | Default | Set with |
|---|---|---|
| `SECRET_KEY` | `"dev"` (development only) | `FLASK_SECRET_KEY` or `SECRET_KEY = "..."` in `config.py` |
| `DATABASE` | `<instance folder>/assets.sqlite` | `FLASK_DATABASE` |
| `MAX_CONTENT_LENGTH` | 1 MiB | `FLASK_MAX_CONTENT_LENGTH` |

The instance folder is Flask's: with this `src/` layout and the editable
install `uv sync` makes, Flask puts it at `src/instance/`. Both it and
`*.sqlite` are git-ignored.

## Checks

```powershell
uv run ruff check
uv run ruff format --check
uv run mypy src
uv run pytest --cov=assetapp
```

The race tests in `tests/test_guards.py` delete a category or holder on a
second connection just before the guarded `INSERT` or `UPDATE` runs, which is
the gap a check-then-write implementation would leave.
`test_harness_catches_check_then_write` shows that such an implementation does
save a broken row under the same harness.

## JSON API

Errors are `{"code": ..., "message": ...}` plus details, for example
`current_version` on a `version_conflict`, `field` on a `duplicate` or
`invalid_reference`, and `errors` (Pydantic's list) on a `validation_error`.

| Method | Path | Body / query | Success |
|---|---|---|---|
| GET | `/api/{categories,employees,locations}/` | | 200, sorted by name |
| POST | same | `{"name": "..."}` | 201 |
| GET | `/api/{list}/<id>` | | 200 |
| PATCH | same | `{"name": "..."}` | 200 |
| DELETE | same | | 204; 409 `in_use` while an asset uses it |
| GET | `/api/assets/` | `?sort=id\|brand\|category&order=asc\|desc&page=1&page_size=20` | 200 `{"items", "total", "page", "page_size"}` |
| POST | `/api/assets/` | `{"serial_number", "category_id", "brand", "description"?, "holder": {"type": "location", "id": 2}}` | 201 |
| GET | `/api/assets/<id>` | | 200 |
| PATCH | same | any fields, plus the `version` you last saw | 200, version + 1; 409 `version_conflict` if stale |
| DELETE | same | `?version=N` (required) | 204; 409 `version_conflict` if stale |

```powershell
$h = @{ "Content-Type" = "application/json" }
irm -Method Post http://127.0.0.1:5000/api/locations/ -Headers $h -Body '{"name":"HQ Floor 2"}'
irm -Method Post http://127.0.0.1:5000/api/assets/ -Headers $h -Body '{"serial_number":"SN-100","category_id":1,"brand":"Apple","holder":{"type":"location","id":1}}'
```

## Web pages

- `/`: the asset table. Category and Brand headers sort (A to Z, Z to A, then
  ID order), with pages of 10 or 20 rows.
- `/assets/new`, `/assets/<id>/edit`: the asset form. Brand fills in the best
  match as you type: Tab or Enter keeps it, Backspace removes it. A save after
  someone else's change shows a version-conflict message with a link to reload.
- `/admin/categories`, `/admin/employees`, `/admin/locations`: add, rename and
  delete.

## Layout

```
src/assetapp/
  __init__.py       create_app()
  db.py             engine, get_session(), init_db(), init-db command
  models.py         Base, SoftDeleteMixin, Category, Employee, Location, Asset
  schemas.py        Pydantic input and output models
  errors.py         AppError and subclasses, plural()
  brands.py         brand suggestions for the asset form, most used first
  seed.py           seed command
  services/         guards.py, lists.py, assets.py: all database reads and writes
  api/              JSON API blueprint (/api)
  web/              HTML pages blueprint (/)
  templates/, static/
tests/              pytest: models, soft delete, holder, guards, API, web, seed
```
