# Home Inventory

A mobile-first Flask + SQLite web app for tracking household items, serial/model numbers, warranties, receipts, and manuals.

## Features

- **Mobile-first UI:** Responsive card feed on phones, toggleable Card/Table view on desktop, instant live search, room/category/warranty filters, and sorting.
- **Recall & Support Ready:** One-tap copy buttons for Serial # and Model # right from the list and item detail views.
- **Attachments & Camera Upload:** Upload receipts, manuals, and serial-plate photos (JPG, PNG, WebP, HEIC, PDF, Office docs) directly from an item's page, tag them, and browse photos in a full-screen lightbox.
- **Warranty Tracking:** Track warranty expiration dates with quick `+1 / +2 / +3 / +5 yr` shortcuts and active/expiring-soon badges.
- **Safe Soft-Delete Trash:** Deleted items and their files stay recoverable in Trash until permanently purged.
- **Insurance Export:** One-click CSV download (`/export/csv`) and print/PDF-ready room-by-room summary report (`/report`).

## Quick Start

```bash
cp .env.example .env
# Edit .env with a real SECRET_KEY
source .venv/bin/activate
python app.py
```
