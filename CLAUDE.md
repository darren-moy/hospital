# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A small patient-records app: plain Python domain modules (stdlib `sqlite3` only) over a single SQLite file, with a read-only Flask web layer on top. There is no CLI yet. The domain modules expose plain functions; [hospital/web/app.py](hospital/web/app.py) calls them and renders Jinja templates from `hospital/web/templates/`. Ruff handles linting and formatting ([ruff.toml](ruff.toml)), and GitHub Actions runs Ruff and the tests on Windows, macOS and Linux. Forms POST with a CSRF token (CSRFProtect), redirect to the chart on success, and re-show the form with the ValueError message (status 400) on failure. `SECRET_KEY` comes from the environment or a gitignored `.env` file (loaded with python-dotenv); the app refuses to start without it. `tests/conftest.py` sets a test-only key.

## Layout

```
hospital/              the app, one Python package (run commands from the repo root)
├── db.py              connection, DB_PATH, init_db()
├── schema.sql         tables and constraints
├── seed.py            fictional demo patients
├── domain/            patients.py, allergies.py, encounters.py, vitals.py, conditions.py
└── web/               app.py (Flask routes) and templates/
tests/                 unit/, regression/, schema/ (generated), conftest.py
```

Import with the full path, e.g. `from hospital.domain.patients import register_patient` and `from hospital import db`.

**Use only fake patient data.** Never put real patient information in `hospital.db`, test fixtures, seed scripts, examples, or commit messages, even for debugging. Use obviously fictional names (e.g. Ada Lovelace) and made-up dates.

## Commands

```bash
# Create / update the database (runs hospital/schema.sql against hospital.db)
python -m hospital.db

# Fill it with fictional demo patients (safe to run again; skips ones already there)
python -m hospital.seed

# Exercise the functions interactively (run from the repo root)
python -c "from hospital.domain.patients import register_patient; print(register_patient('Ada', 'Lovelace', '1815-12-10', 'F'))"

# Run the web app at http://127.0.0.1:5001 (debug mode only when FLASK_DEBUG=1; not 5000, which macOS's AirPlay Receiver uses)
python -m hospital.web.app

# Tests
python -m pytest tests
python -m pytest tests/schema/test_vitals.py::test_name   # single test

# Lint and format (CI runs both checks)
ruff check .
ruff format .
```

This project is worked on from both Windows and macOS. `venv/` lives at the repo root and is gitignored, so each machine needs its own. Install dependencies with `pip install -r requirements-dev.txt` (app plus pytest); a server only needs `requirements.txt`. Use Python 3.15 on both machines (the python.org installer), matching CI. Activate the venv first so that `python` resolves on both systems:

| | Create | Activate | Interpreter path |
| --- | --- | --- | --- |
| **Windows** | `py -3.15 -m venv venv` | `venv\Scripts\activate` | `venv/Scripts/python.exe` |
| **macOS** | `python3.15 -m venv venv` | `source venv/bin/activate` | `venv/bin/python` |

Don't build the venv from macOS's `/usr/bin/python3`: it is 3.9, and the pinned packages (e.g. click 8.2+, pytest 9) need 3.10+. `STRICT` tables need SQLite 3.37+, and Python uses its own bundled SQLite; the python.org 3.15 build is well past that, but an older `python3` on PATH (e.g. 3.10.2 with SQLite 3.35.5) fails with `near "STRICT": syntax error`. Rerunning `venv` over an existing one doesn't replace its Python, so delete `venv/` first. Check the version with `python -c "import sqlite3; print(sqlite3.sqlite_version)"`.

`tests/conftest.py` has an autouse fixture that points `db.DB_PATH` at a temporary file, so tests never touch `hospital.db`. It also provides `patient`, `open_encounter`, and `closed_encounter` fixtures. `tests/schema/` is generated and maintained by the `schema-test-writer` agent (`.claude/agents/`); put hand-written tests elsewhere under `tests/`:

- `tests/unit/`: each module's functions and the Flask routes (happy paths, limits, error messages). Tests marked `xfail(strict=True)` document known bugs; when you fix one, pytest fails until you remove the marker.
- `tests/regression/`: one test per bug we already fixed. When you fix a bug, add a test here that fails without the fix.

Run one group with `python -m pytest tests/unit`, `tests/regression` or `tests/schema`. Give test files unique names across folders, since the folders have no `__init__.py`.

`DB_PATH` in [hospital/db.py](hospital/db.py) is anchored to the project folder (`hospital.db` next to the `hospital/` package), so it no longer depends on the current working directory. Run the `python -m hospital...` commands from the repo root so Python can find the package. `*.db` files are gitignored.

## Architecture

- **[hospital/schema.sql](hospital/schema.sql)** is the source of truth for data rules. Every table uses `CREATE TABLE IF NOT EXISTS`, so running `init_db()` again will **not** change a table that already exists in `hospital.db`. When you change an existing table's definition, delete and rebuild the database (or write a migration).
- **[hospital/db.py](hospital/db.py)**: `get_connection()` turns on `PRAGMA foreign_keys = ON` (SQLite leaves foreign keys off by default) and sets `row_factory = sqlite3.Row`. Always get connections through this function. Each public function opens its own connection with `with get_connection() as conn:`, which commits on success and rolls back on exception. It does not close the connection.
- **Domain modules** (in [hospital/domain/](hospital/domain/): `patients.py`, `allergies.py`, `encounters.py`, `vitals.py`, `conditions.py`) each have one table and follow the same pattern:
  1. Validate and normalize the inputs in Python (strip, lowercase/uppercase, length checks), raising `ValueError` with a message the user can read.
  2. Turn the patient's MRN into the internal `patients.id` with `patients._get_patient_id(conn, mrn)`, which raises `ValueError` if no patient has that MRN. Public APIs take the **MRN**, never the internal id.
  3. Run parameterized SQL, and translate `sqlite3.IntegrityError` into a `ValueError` with a domain-specific message.
  4. Return `dict(row)` or `[dict(row) ...]`, never raw `sqlite3.Row` objects.
- **[hospital/web/app.py](hospital/web/app.py)** is a thin Flask layer: routes call the public domain functions, catch `ValueError` to show its message on the page, and pass the returned dicts to templates. Keep SQL and validation in the domain modules, not in routes. Jinja autoescaping stays on; never use `|safe` or `Markup()` on stored data. Timestamps are shown with the chart template's `local_time` macro, which renders the UTC text plus a `<time datetime="...Z">` that a script in `base.html` converts to the viewer's local time.
- **Validation is duplicated on purpose**: Python constants (`VALID_SEX`, `MAX_NAME_LENGTH`, `VALID_TYPES`, etc.) mirror the `CHECK` constraints in `schema.sql`. When you change one, change the other.
- **MRNs** are stored as TEXT. They are generated sequentially, starting at `100001`, by `_next_mrn()` using `MAX(CAST(mrn AS INTEGER)) + 1` inside the same transaction as the insert.
- **Invariants enforced in the database**:
  - Allergies are unique per `(patient_id, substance)`, and `substance` uses `COLLATE NOCASE`.
  - A patient can have at most one open encounter (partial unique index `one_open_encounter_per_patient`). `status`/`ended_at` must agree: an open encounter has no `ended_at`, and a closed one must have it.
  - All foreign keys are `ON DELETE RESTRICT`. You cannot delete a patient who has related rows.
  - Timestamps are SQLite `CURRENT_TIMESTAMP` text (UTC). Dates are ISO `YYYY-MM-DD` text.
- **`vitals`** is a `STRICT` table linked to `encounters`, not to patients, so `vitals.py` functions take an `encounter_id` instead of an MRN. Its Python ranges and display labels live in one `VITALS` dict; keep it in sync with the schema's CHECKs. Only `record_vitals` (not the schema) enforces that the encounter is open. Because it is `STRICT`, a value that can't be converted to its column type without loss is rejected. For example, the INTEGER vitals reject `72.5` (though SQLite still accepts `'72'` and `72.0`, which Python rejects first), while `temperature_f` is REAL so it can hold `98.6`. Blood pressure has to be recorded as a pair (systolic and diastolic both present or both null), and each row needs at least one vital sign.
