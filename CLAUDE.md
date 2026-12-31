# Working on Granary

Self-hosted inventory for stored food, water, medicine and ammunition. Python (FastAPI) and SQLite, with a plain JavaScript front end. No build step: it must stay light enough for a Raspberry Pi and work without internet.

## Run it without Docker
```bash
python3 -m venv .venv && . .venv/bin/activate      # Debian: apt install python3-venv
pip install -r requirements.txt pytest
python -m pytest -q
GRANARY_DB=./dev.db uvicorn app.main:app --reload --port 8420
```

## Layout
| Path | What |
|---|---|
| `app/main.py` | Web API, request checks, printable labels |
| `app/inventory.py` | Check in/out, undo, totals |
| `app/units.py` | Cups, servings and weight as parts of a package |
| `app/codes.py` | Barcode normalising; GS1 2D codes with expiration dates |
| `app/lookup.py` | Open Food Facts and openFDA |
| `app/alerts.py` | Gmail OAuth, ntfy, the warning digest |
| `app/backups.py` | Nightly backups, pruning, restore |
| `app/updates.py` | Checks GitHub releases; asks the host to update |
| `app/scheduler.py` | Runs the backup and the warnings once a day |
| `app/db.py` | Schema and default settings |
| `app/static/` | The screens |
| `app/static/brand/`, `brand/` | Logo, icons and fonts the app serves; print versions and `build.py` |
| `install.sh`, `compose.yml` | What users install |
| `.github/workflows/ci.yml` | Tests, builds the amd64/arm64 image, then runs the real installer on machines with Docker removed |

## Rules that aren't obvious
- **Stock lives in lots** (item + place + dates + packaging). Every change is an `events` row; one scan shares a `txn`, which is what undo reverses. Change stock through `inventory.py` only.
- **`due_on` means "best by"; "expires" for medicine; "rotate by" when the product has `rotate_days`.**
- **Shelf life is separate, and only for food and other items that aren't rotated:** `packed_on` + `shelf_months` on the lot, worked out by `inventory.ENDS`. When it's set, it decides what to use first and what counts as past. The product's `packaging` and `shelf_months` are only the defaults for new lots.
- **Alert settings are kept per kind of date** (`best_by`, `shelf_life`, `expires`, `rotate`): defaults in the `warn` setting, and only the differences in a product's `warn`. Read them through `inventory.warn_settings`.
- **Tags are worked out from the dates** in `inventory.tags`, never stored. They don't depend on alerts being on.
- **Quantities are always in packages**, and can be fractions: a cup from a 5 lb bag is 0.08. Convert through `units.per_package`; never store cups or pounds as stock.
- **Weight is stored in grams (`net_g`) and volume in gallons**, whatever unit was typed. `weight_unit` and `volume_unit` only control how the form shows them.
- **Macros are per serving**; `servings` is per package. Unknown is NULL, never 0, so incomplete items can be flagged.
- Barcodes are stored in one canonical form (`codes.normalise`): UPC-A where possible. UPC-E is expanded.
- **Releasing:** raise `__version__` and add a matching `CHANGELOG.md` section. GitHub publishes the release once every test passes, and that is what "Check for updates" finds.
- **The app never gets the Docker socket.** "Update now" creates `/update/ask/request`; `granary-update.path` on the host then runs `install.sh`. Never read anything from that file, and never write as root into `ask`, which the container controls.
- Never hold a database transaction open during a network call.
- The security policy blocks inline styles and scripts, including `style=` inside SVG. Product names come from the internet: insert them as text (`h()` in `app.js`, `escape()` in Python).
- Every non-GET request needs the `X-Granary: 1` header. This blocks other websites from changing the inventory.
- Tokens are write-only through the API, and are stripped from backups. A new secret setting must be added to `SECRETS` in `backups.py`.
- Schema changes need a migration keyed on `PRAGMA user_version` in `db.init()`, and a higher `SCHEMA_VERSION`. Restoring an old backup runs the same migration.
- Brand: the lantern with a grain for a flame. Logo files come from `brand/build.py`; edit that, not the SVGs. Below about 32 px use `favicon.svg`. Lamp yellow `#ffc93c` is the only accent; green and orange are reserved for check in and check out. No military theme.
- Text: Title Case for headings, buttons, labels and short notes; ordinary sentences stay as sentences.
- Measurements are US units (gallons).
