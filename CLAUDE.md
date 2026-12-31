# CLAUDE.md

This file provides guidance when working with code in this repository.

## Application Overview

A mobile-first Flask + SQLite home inventory application for tracking household items, serial/model numbers, rooms, categories, warranties, purchase records, and file attachments (receipts, manuals, serial-plate photos). Designed for fast phone access during recalls, warranty claims, and insurance reporting.

## Running Locally

```bash
source ./.venv/bin/activate
python app.py
```

Or in production with Gunicorn:

```bash
gunicorn --bind 0.0.0.0:5010 --workers 2 --threads 4 --forwarded-allow-ips=127.0.0.1 app:app
```

## Architecture

- **Backend (`app.py`):** Flask + Flask-SQLAlchemy with idempotent SQLite migrations (`migrate_db()`), session CSRF protection, soft-delete Trash/Restore, CSV export (`/export/csv`), print-ready Insurance Report (`/report`), and JSON endpoints (`/api/health`, `/api/items`).
- **Frontend (`templates/`, `static/`):** Self-contained mobile-first HTML/CSS/JS with zero external CDNs — responsive card view on phones + toggleable table/card view on desktop, instant client-side search/filters/sorting, one-tap copy for serial & model numbers, image gallery with full-screen lightbox, warranty quick-fill shortcuts, and inline file uploads (supporting JPG, PNG, WebP, HEIC/HEIF, PDF, Office docs).
- **Database (`instance/home_inventory.db`):** `items` and `attachments` tables with SQLite WAL mode and foreign keys enabled.
- **Attachments (`uploads/`):** Collision-safe timestamp + UUID filenames, optional attachment labels (`Receipt`, `Serial Plate`, `Manual`, `Photo`, `Warranty`, `Other`), gitignored.

## Tests

```bash
pytest -v
```
