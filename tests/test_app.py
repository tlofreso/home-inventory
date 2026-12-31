from __future__ import annotations

import io
import os
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

os.environ["HOME_INVENTORY_SKIP_INIT_DB"] = "true"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as hi  # noqa: E402


@pytest.fixture()
def client_env(tmp_path: Path):
    db_path = tmp_path / "test_inventory.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    flask_app = hi.create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_FOLDER": str(upload_dir),
            "CSRF_ENABLED": True,
        }
    )

    with flask_app.test_client() as client:
        yield flask_app, client, db_path, upload_dir

    with flask_app.app_context():
        hi.db.session.remove()
        hi.db.engine.dispose()


def _get_csrf(client, path: str = "/add") -> str:
    resp = client.get(path)
    assert resp.status_code == 200
    marker = 'name="csrf_token" value="'
    html = resp.get_data(as_text=True)
    idx = html.index(marker) + len(marker)
    return html[idx : html.index('"', idx)]


def test_health_and_empty_index(client_env):
    _, client, _, _ = client_env
    assert client.get("/api/health").get_json() == {"status": "ok"}
    assert client.get("/api/items").get_json() == []
    res = client.get("/")
    assert res.status_code == 200
    assert "Household Inventory" in res.get_data(as_text=True)


def test_csrf_blocks_forged_post(client_env):
    flask_app, client, _, _ = client_env
    res = client.post("/add", data={"friendly_name": "Forged Item"})
    assert res.status_code == 302
    with flask_app.app_context():
        assert hi.Item.query.count() == 0


def test_full_crud_warranties_duplicate_and_url_validation(client_env):
    flask_app, client, _, _ = client_env
    token = _get_csrf(client, "/add")

    today = date.today()
    expiring_soon = (today + timedelta(days=20)).isoformat()

    # Add item with valid data + unsafe javascript: URL (stripped to None)
    resp = client.post(
        "/add",
        data={
            "csrf_token": token,
            "friendly_name": "Garage Fridge",
            "model_name": "LG French Door",
            "model_number": "LRFXS2503S",
            "serial_number": "SN-12345-ABC",
            "manufacturer": "LG",
            "room": "Garage",
            "category": "Appliance",
            "vendor": "Costco",
            "purchase_date": "2024-06-15",
            "purchase_price": "$1,499.99",
            "warranty_expires": expiring_soon,
            "product_url": "javascript:alert(1)",
            "description": "Filter: LT1000P",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Garage Fridge" in html
    assert "SN-12345-ABC" in html
    assert "Warranty expires in" in html
    assert "javascript:alert" not in html

    with flask_app.app_context():
        item = hi.Item.query.first()
        assert item is not None
        assert item.purchase_price == 1499.99
        assert item.product_url is None
        assert item.warranty_status == "expiring"
        item_id = item.id

    # Edit item with valid URL (auto-prepends https://)
    token = _get_csrf(client, f"/edit/{item_id}")
    edit_resp = client.post(
        f"/edit/{item_id}",
        data={
            "csrf_token": token,
            "friendly_name": "Garage Fridge",
            "model_name": "LG French Door",
            "model_number": "LRFXS2503S",
            "serial_number": "SN-12345-ABC",
            "manufacturer": "LG",
            "room": "Garage",
            "category": "Appliance",
            "vendor": "Costco",
            "purchase_date": "2024-06-15",
            "purchase_price": "1599.00",
            "warranty_expires": (today + timedelta(days=365)).isoformat(),
            "product_url": "www.lg.com/us/support",
            "description": "Filter: LT1000P",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert "https://www.lg.com/us/support" in edit_resp.get_data(as_text=True)

    # Duplicate prefill leaves serial blank
    dup_resp = client.get(f"/add?duplicate={item_id}")
    assert dup_resp.status_code == 200
    dup_html = dup_resp.get_data(as_text=True)
    assert 'value="Garage Fridge"' in dup_html
    assert "SN-12345-ABC" not in dup_html

    # JSON API returns enriched dict
    api_list = client.get("/api/items").get_json()
    assert len(api_list) == 1
    assert api_list[0]["room"] == "Garage"
    assert api_list[0]["warranty_status"] == "active"


def test_attachments_collision_safety_heic_labeling_and_bulk_delete(client_env):
    flask_app, client, _, upload_dir = client_env
    token = _get_csrf(client, "/add")

    # Upload two files with the EXACT same filename + a HEIC file + an unsupported .exe
    resp = client.post(
        "/add",
        data={
            "csrf_token": token,
            "friendly_name": "Car Seat",
            "manufacturer": "Graco",
            "attachment_label": "Receipt",
            "attachments": [
                (io.BytesIO(b"img-one"), "image.jpg"),
                (io.BytesIO(b"img-two"), "image.jpg"),
                (io.BytesIO(b"heic-bytes"), "serial.heic"),
                (io.BytesIO(b"bad"), "malware.exe"),
            ],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Skipped unsupported file type: malware.exe" in body

    with flask_app.app_context():
        item = hi.Item.query.first()
        assert len(item.attachments) == 3
        filenames = {a.filename for a in item.attachments}
        assert len(filenames) == 3
        contents = {(upload_dir / a.filename).read_bytes() for a in item.attachments}
        assert contents == {b"img-one", b"img-two", b"heic-bytes"}
        assert all(a.label == "Receipt" for a in item.attachments)
        item_id = item.id
        att_ids = [a.id for a in item.attachments]

    # Quick-upload from detail page + inline label update
    token = _get_csrf(client, f"/item/{item_id}")
    up = client.post(
        f"/item/{item_id}/attachments",
        data={
            "csrf_token": token,
            "attachment_label": "Manual",
            "attachments": [(io.BytesIO(b"%PDF-1.4"), "manual.pdf")],
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up.status_code == 200
    assert "manual.pdf" in up.get_data(as_text=True)

    # Update label on first attachment
    lbl_res = client.post(
        f"/attachment/{att_ids[0]}/label",
        data={"csrf_token": token, "label": "Serial Plate", "next": f"/item/{item_id}"},
        follow_redirects=False,
    )
    assert lbl_res.status_code == 302
    with flask_app.app_context():
        assert hi.db.session.get(hi.Attachment, att_ids[0]).label == "Serial Plate"

    # Inline preview serves with Cache-Control
    dl = client.get(f"/attachment/{att_ids[0]}?inline=1")
    assert dl.status_code == 200
    assert "private" in dl.headers.get("Cache-Control", "")

    # Bulk delete two attachments
    bulk = client.post(
        "/delete_attachments_bulk",
        data={"csrf_token": token, "attachment_ids": [str(att_ids[0]), str(att_ids[1])]},
        follow_redirects=True,
    )
    assert bulk.status_code == 200
    with flask_app.app_context():
        assert hi.Attachment.query.count() == 2


def test_soft_delete_trash_restore_and_purge(client_env):
    flask_app, client, _, upload_dir = client_env
    token = _get_csrf(client, "/add")

    client.post(
        "/add",
        data={
            "csrf_token": token,
            "friendly_name": "Lawn Mower",
            "purchase_price": "450",
            "attachments": [(io.BytesIO(b"receipt-data"), "mower.pdf")],
        },
        content_type="multipart/form-data",
    )
    with flask_app.app_context():
        item = hi.Item.query.first()
        item_id = item.id
        stored_file = upload_dir / item.attachments[0].filename
        assert stored_file.is_file()

    # Soft-delete moves to Trash and keeps file on disk
    token = _get_csrf(client, f"/item/{item_id}")
    client.post(f"/delete/{item_id}", data={"csrf_token": token})
    assert client.get(f"/item/{item_id}").status_code == 404
    assert client.get("/api/items").get_json() == []
    assert stored_file.is_file()

    trash_html = client.get("/trash").get_data(as_text=True)
    assert "Lawn Mower" in trash_html

    # Restore brings it back
    token = _get_csrf(client, "/trash")
    client.post(f"/trash/{item_id}/restore", data={"csrf_token": token})
    assert client.get(f"/item/{item_id}").status_code == 200
    assert len(client.get("/api/items").get_json()) == 1

    # Soft-delete again, then permanently purge -> removes DB row AND file
    client.post(f"/delete/{item_id}", data={"csrf_token": token})
    client.post(f"/trash/{item_id}/purge", data={"csrf_token": token})
    assert not stored_file.exists()
    with flask_app.app_context():
        assert hi.Item.query.count() == 0


def test_csv_export_and_insurance_report(client_env):
    _, client, _, _ = client_env
    token = _get_csrf(client, "/add")
    client.post(
        "/add",
        data={
            "csrf_token": token,
            "friendly_name": "Espresso Machine",
            "manufacturer": "Breville",
            "model_number": "BES870XL",
            "serial_number": "BRV-999",
            "room": "Kitchen",
            "category": "Appliance",
            "purchase_price": "749.95",
        },
    )

    csv_resp = client.get("/export/csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    csv_text = csv_resp.get_data(as_text=True)
    assert "Espresso Machine" in csv_text
    assert "BRV-999" in csv_text
    assert "749.95" in csv_text

    rep = client.get("/report")
    assert rep.status_code == 200
    rep_html = rep.get_data(as_text=True)
    assert "Kitchen" in rep_html
    assert "$749.95" in rep_html


def test_legacy_database_migration_preserves_existing_data(tmp_path: Path):
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE items (
            id INTEGER NOT NULL PRIMARY KEY,
            model_name VARCHAR(100),
            model_number VARCHAR(100),
            serial_number VARCHAR(100),
            manufacturer VARCHAR(100),
            manufactured_date DATE,
            description TEXT,
            friendly_name VARCHAR(100),
            purchase_date DATE,
            purchase_price FLOAT,
            created_at DATETIME
        );
        CREATE TABLE attachments (
            id INTEGER NOT NULL PRIMARY KEY,
            item_id INTEGER NOT NULL REFERENCES items(id),
            filename VARCHAR(255) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            file_size INTEGER,
            content_type VARCHAR(100),
            created_at DATETIME
        );
        INSERT INTO items (id, friendly_name, model_name, serial_number, purchase_price)
        VALUES (1, 'Legacy Dishwasher', 'Bosch 800', 'SHPM88Z75N-1', 1199.0);
        INSERT INTO attachments (id, item_id, filename, original_filename, file_size, content_type)
        VALUES (1, 1, '20250530_receipt.pdf', 'receipt.pdf', 1024, 'application/pdf');
        """
    )
    conn.commit()
    conn.close()

    flask_app = hi.create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
            "UPLOAD_FOLDER": str(tmp_path),
        }
    )
    with flask_app.app_context():
        # Running migrate_db again is idempotent
        hi.migrate_db(flask_app)

        item = hi.db.session.get(hi.Item, 1)
        assert item is not None
        assert item.friendly_name == "Legacy Dishwasher"
        assert item.serial_number == "SHPM88Z75N-1"
        assert item.room is None
        assert item.deleted_at is None
        assert len(item.attachments) == 1
        assert item.attachments[0].original_filename == "receipt.pdf"
        assert item.attachments[0].label is None
        hi.db.session.remove()
        hi.db.engine.dispose()
