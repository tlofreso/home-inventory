from __future__ import annotations

import csv
import io
import os
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent

DEFAULT_ROOMS: tuple[str, ...] = (
    "Kitchen",
    "Living Room",
    "Master Bedroom",
    "Bedroom",
    "Kids Room",
    "Office",
    "Bathroom",
    "Laundry",
    "Garage",
    "Basement",
    "Attic",
    "Yard & Outdoor",
    "Vehicle",
)

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "Appliance",
    "Electronics",
    "Furniture",
    "Kids & Baby",
    "Tools & Garage",
    "Outdoor & Lawn",
    "Bikes & Gear",
    "HVAC & Utilities",
    "Kitchen",
    "Other",
)

ATTACHMENT_LABELS: tuple[str, ...] = (
    "Receipt",
    "Serial Plate",
    "Manual",
    "Photo",
    "Warranty",
    "Other",
)

ALLOWED_EXTENSIONS = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "heic",
    "heif",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "csv",
}
IMAGE_THUMBNAIL_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
INLINE_PREVIEW_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "gif", "webp", "heic", "heif"}

db = SQLAlchemy()


def _parse_max_upload_mb() -> int | float | None:
    raw_value = os.environ.get("MAX_UPLOAD_MB", "").strip()
    if not raw_value:
        return None
    try:
        mb = float(raw_value)
        if mb <= 0:
            return None
        return int(mb) if mb.is_integer() else mb
    except ValueError:
        return None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean_str(value: str | None, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if max_len is not None:
        cleaned = cleaned[:max_len]
    return cleaned


def _normalize_url(value: str | None) -> str | None:
    cleaned = _clean_str(value, max_len=500)
    if not cleaned:
        return None
    if "://" not in cleaned and not cleaned.startswith(("/", "mailto:", "javascript:", "data:")):
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def validate_date(date_str: str | None) -> date | None:
    cleaned = _clean_str(date_str)
    if not cleaned:
        return None
    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None


def validate_price(price_str: str | None) -> float | None:
    cleaned = _clean_str(price_str)
    if not cleaned:
        return None
    cleaned = cleaned.replace("$", "").replace(",", "")
    try:
        val = float(cleaned)
        return val if val >= 0 else None
    except ValueError:
        return None


def allowed_file(filename: str | None) -> bool:
    return bool(filename and "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS)


def _file_ext(filename: str | None) -> str:
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].lower()


def _safe_next_url(candidate: str | None, fallback: str) -> str:
    if not candidate:
        return fallback
    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc or not candidate.startswith("/"):
        return fallback
    return candidate


class Item(db.Model):
    __tablename__ = "items"

    id = db.Column(db.Integer, primary_key=True)
    model_name = db.Column(db.String(100))
    model_number = db.Column(db.String(100))
    serial_number = db.Column(db.String(100))
    manufacturer = db.Column(db.String(100))
    manufactured_date = db.Column(db.Date)
    description = db.Column(db.Text)
    friendly_name = db.Column(db.String(100))
    purchase_date = db.Column(db.Date)
    purchase_price = db.Column(db.Float)
    room = db.Column(db.String(80))
    category = db.Column(db.String(80))
    vendor = db.Column(db.String(120))
    warranty_expires = db.Column(db.Date)
    product_url = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=_utcnow)
    updated_at = db.Column(db.DateTime, default=_utcnow, onupdate=_utcnow)
    deleted_at = db.Column(db.DateTime, default=None, index=True)

    attachments = db.relationship(
        "Attachment",
        backref="item",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="Attachment.created_at.desc(), Attachment.id.desc()",
    )

    @property
    def display_title(self) -> str:
        return self.friendly_name or self.model_name or f"Item #{self.id}"

    @property
    def subtitle(self) -> str | None:
        if self.friendly_name and self.model_name and self.friendly_name.lower() != self.model_name.lower():
            return self.model_name
        return None

    @property
    def warranty_status(self) -> str:
        """Return 'none', 'expired', 'expiring' (within 60 days), or 'active'."""
        if not self.warranty_expires:
            return "none"
        today = date.today()
        if self.warranty_expires < today:
            return "expired"
        if self.warranty_expires <= today + timedelta(days=60):
            return "expiring"
        return "active"

    @property
    def warranty_days_left(self) -> int | None:
        if not self.warranty_expires:
            return None
        return (self.warranty_expires - date.today()).days

    @property
    def primary_thumbnail(self) -> Attachment | None:
        for att in self.attachments:
            if _file_ext(att.original_filename) in IMAGE_THUMBNAIL_EXTENSIONS:
                return att
        return None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "display_title": self.display_title,
            "friendly_name": self.friendly_name,
            "model_name": self.model_name,
            "model_number": self.model_number,
            "serial_number": self.serial_number,
            "manufacturer": self.manufacturer,
            "room": self.room,
            "category": self.category,
            "vendor": self.vendor,
            "manufactured_date": self.manufactured_date.isoformat() if self.manufactured_date else None,
            "purchase_date": self.purchase_date.isoformat() if self.purchase_date else None,
            "purchase_price": self.purchase_price,
            "warranty_expires": self.warranty_expires.isoformat() if self.warranty_expires else None,
            "warranty_status": self.warranty_status,
            "product_url": self.product_url,
            "description": self.description,
            "attachment_count": len(self.attachments),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Attachment(db.Model):
    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("items.id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    file_size = db.Column(db.Integer)
    content_type = db.Column(db.String(100))
    label = db.Column(db.String(40))
    created_at = db.Column(db.DateTime, default=_utcnow)

    @property
    def extension(self) -> str:
        return _file_ext(self.original_filename)

    @property
    def is_image(self) -> bool:
        return self.extension in IMAGE_THUMBNAIL_EXTENSIONS

    @property
    def can_preview(self) -> bool:
        return self.extension in INLINE_PREVIEW_EXTENSIONS


_ITEM_MIGRATIONS: list[tuple[str, str]] = [
    ("room", "VARCHAR(80)"),
    ("category", "VARCHAR(80)"),
    ("vendor", "VARCHAR(120)"),
    ("warranty_expires", "DATE"),
    ("product_url", "VARCHAR(500)"),
    ("updated_at", "DATETIME"),
    ("deleted_at", "DATETIME"),
]

_ATTACHMENT_MIGRATIONS: list[tuple[str, str]] = [
    ("label", "VARCHAR(40)"),
]


def _configure_sqlite_engine(app_instance: Flask) -> None:
    uri = str(app_instance.config.get("SQLALCHEMY_DATABASE_URI", ""))
    if not uri.startswith("sqlite"):
        return
    with app_instance.app_context():
        engine = db.engine

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            if ":memory:" not in uri:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()


def migrate_db(app_instance: Flask | None = None) -> None:
    """Create missing tables and add any new columns idempotently."""
    target = app_instance or current_app
    with target.app_context():
        db.create_all()
        if not str(target.config.get("SQLALCHEMY_DATABASE_URI", "")).startswith("sqlite"):
            return

        with db.engine.begin() as conn:
            for table_name, migrations in (
                ("items", _ITEM_MIGRATIONS),
                ("attachments", _ATTACHMENT_MIGRATIONS),
            ):
                existing = {
                    row[1]
                    for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
                }
                for col_name, col_type in migrations:
                    if col_name not in existing:
                        try:
                            conn.execute(
                                text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}")
                            )
                        except OperationalError as exc:
                            if "duplicate column name" not in str(exc).lower():
                                raise
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_items_deleted_at ON items (deleted_at)")
            )


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def _active_items_query():
    return Item.query.filter(Item.deleted_at.is_(None))


def _trash_count() -> int:
    return Item.query.filter(Item.deleted_at.is_not(None)).count()


def _form_suggestions() -> dict[str, list[str]]:
    active = _active_items_query().all()
    rooms = sorted({*DEFAULT_ROOMS, *(i.room for i in active if i.room)})
    categories = sorted({*DEFAULT_CATEGORIES, *(i.category for i in active if i.category)})
    manufacturers = sorted({i.manufacturer for i in active if i.manufacturer})
    vendors = sorted({i.vendor for i in active if i.vendor})
    return {
        "rooms": rooms,
        "categories": categories,
        "manufacturers": manufacturers,
        "vendors": vendors,
    }


def _apply_item_form(item: Item, form) -> None:
    item.friendly_name = _clean_str(form.get("friendly_name"), 100)
    item.model_name = _clean_str(form.get("model_name"), 100)
    item.model_number = _clean_str(form.get("model_number"), 100)
    item.serial_number = _clean_str(form.get("serial_number"), 100)
    item.manufacturer = _clean_str(form.get("manufacturer"), 100)
    item.room = _clean_str(form.get("room"), 80)
    item.category = _clean_str(form.get("category"), 80)
    item.vendor = _clean_str(form.get("vendor"), 120)
    item.manufactured_date = validate_date(form.get("manufactured_date"))
    item.purchase_date = validate_date(form.get("purchase_date"))
    item.warranty_expires = validate_date(form.get("warranty_expires"))
    item.purchase_price = validate_price(form.get("purchase_price"))
    item.product_url = _normalize_url(form.get("product_url"))
    item.description = _clean_str(form.get("description"))
    item.updated_at = _utcnow()


def save_attachment(file, item_id: int, label: str | None = None) -> tuple[Attachment | None, str | None]:
    if not file or not file.filename:
        return None, None
    if not allowed_file(file.filename):
        return None, f"Skipped unsupported file type: {file.filename}"

    original_filename = secure_filename(file.filename) or "attachment"
    unique_prefix = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}_"
    filename = unique_prefix + original_filename

    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_path = upload_dir / filename
    file.save(str(file_path))

    file_size = file_path.stat().st_size
    clean_label = _clean_str(label, 40)
    if clean_label and clean_label not in ATTACHMENT_LABELS:
        clean_label = "Other"

    attachment = Attachment(
        item_id=item_id,
        filename=filename,
        original_filename=original_filename,
        file_size=file_size,
        content_type=file.content_type,
        label=clean_label,
    )
    db.session.add(attachment)
    return attachment, None


def _remove_attachment_file(attachment: Attachment) -> None:
    file_path = Path(current_app.config["UPLOAD_FOLDER"]) / attachment.filename
    if file_path.is_file():
        file_path.unlink(missing_ok=True)


def create_app(config_overrides: dict | None = None) -> Flask:
    flask_app = Flask(__name__, instance_path=str(BASE_DIR / "instance"))

    max_upload_mb = _parse_max_upload_mb()
    flask_app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///home_inventory.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        UPLOAD_FOLDER=os.environ.get("UPLOAD_FOLDER", str(BASE_DIR / "uploads")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true",
        CSRF_ENABLED=True,
        MAX_UPLOAD_MB=max_upload_mb,
        MAX_CONTENT_LENGTH=int(max_upload_mb * 1024 * 1024) if max_upload_mb is not None else None,
    )
    if config_overrides:
        flask_app.config.update(config_overrides)

    db.init_app(flask_app)

    @flask_app.before_request
    def _verify_csrf():
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None
        if not current_app.config.get("CSRF_ENABLED", True):
            return None
        expected = session.get("_csrf_token")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            flash("Your session expired or the form token was invalid. Please try again.", "danger")
            return redirect(request.referrer or url_for("index"))
        return None

    @flask_app.context_processor
    def inject_globals() -> dict:
        return {
            "max_upload_mb": current_app.config.get("MAX_UPLOAD_MB"),
            "csrf_token": get_csrf_token,
            "attachment_labels": ATTACHMENT_LABELS,
            "trash_count": _trash_count(),
            "today_iso": date.today().isoformat(),
        }

    @flask_app.errorhandler(413)
    def request_entity_too_large(_error):
        limit_mb = current_app.config.get("MAX_UPLOAD_MB")
        if limit_mb is not None:
            flash(f"Upload exceeds the maximum allowed size of {limit_mb} MB.", "danger")
        else:
            flash("Upload is too large.", "danger")
        return redirect(request.referrer or url_for("index"))

    @flask_app.route("/api/health")
    def api_health():
        return jsonify({"status": "ok"})

    @flask_app.route("/api/items")
    def api_items():
        items = _active_items_query().all()
        items.sort(key=lambda i: i.display_title.lower())
        return jsonify([item.to_dict() for item in items])

    @flask_app.route("/")
    def index():
        items = _active_items_query().all()
        items.sort(key=lambda i: i.display_title.lower())

        total_value = sum(i.purchase_price for i in items if i.purchase_price is not None)
        attachment_total = sum(len(i.attachments) for i in items)
        warranties_active = sum(1 for i in items if i.warranty_status in {"active", "expiring"})
        warranties_expiring = sum(1 for i in items if i.warranty_status == "expiring")

        rooms = sorted({i.room for i in items if i.room})
        categories = sorted({i.category for i in items if i.category})

        return render_template(
            "index.html",
            items=items,
            total_value=total_value,
            attachment_total=attachment_total,
            warranties_active=warranties_active,
            warranties_expiring=warranties_expiring,
            rooms=rooms,
            categories=categories,
        )

    @flask_app.route("/item/<int:id>")
    def view_item(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is not None:
            abort(404)
        image_attachments = [a for a in item.attachments if a.is_image]
        doc_attachments = [a for a in item.attachments if not a.is_image]
        return render_template(
            "view.html",
            item=item,
            image_attachments=image_attachments,
            doc_attachments=doc_attachments,
        )

    @flask_app.route("/add", methods=["GET", "POST"])
    def add_item():
        suggestions = _form_suggestions()
        prefill = None
        duplicate_id = request.args.get("duplicate", type=int)
        if request.method == "GET" and duplicate_id:
            source = db.session.get(Item, duplicate_id)
            if source is not None and source.deleted_at is None:
                prefill = source

        if request.method == "POST":
            item = Item()
            _apply_item_form(item, request.form)

            if not (item.friendly_name or item.model_name or item.model_number or item.manufacturer):
                flash("Please provide at least a name, model, or manufacturer.", "danger")
                return render_template("form.html", mode="add", item=item, suggestions=suggestions)

            upload_label = request.form.get("attachment_label")
            warnings: list[str] = []
            try:
                db.session.add(item)
                db.session.flush()
                for file in request.files.getlist("attachments"):
                    if file and file.filename:
                        _, warn = save_attachment(file, item.id, label=upload_label)
                        if warn:
                            warnings.append(warn)
                db.session.commit()
                for warn in warnings:
                    flash(warn, "warning")
                flash(f"Added “{item.display_title}”.", "success")
                return redirect(url_for("view_item", id=item.id))
            except Exception as exc:
                db.session.rollback()
                flash(f"Error adding item: {exc}", "danger")
                return render_template("form.html", mode="add", item=item, suggestions=suggestions)

        return render_template("form.html", mode="add", item=prefill, suggestions=suggestions)

    @flask_app.route("/edit/<int:id>", methods=["GET", "POST"])
    def edit_item(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is not None:
            abort(404)
        suggestions = _form_suggestions()

        if request.method == "POST":
            _apply_item_form(item, request.form)
            if not (item.friendly_name or item.model_name or item.model_number or item.manufacturer):
                flash("Please provide at least a name, model, or manufacturer.", "danger")
                return render_template("form.html", mode="edit", item=item, suggestions=suggestions)

            upload_label = request.form.get("attachment_label")
            warnings: list[str] = []
            try:
                for file in request.files.getlist("attachments"):
                    if file and file.filename:
                        _, warn = save_attachment(file, item.id, label=upload_label)
                        if warn:
                            warnings.append(warn)
                db.session.commit()
                for warn in warnings:
                    flash(warn, "warning")
                flash(f"Saved changes to “{item.display_title}”.", "success")
                return redirect(url_for("view_item", id=item.id))
            except Exception as exc:
                db.session.rollback()
                flash(f"Error updating item: {exc}", "danger")

        return render_template("form.html", mode="edit", item=item, suggestions=suggestions)

    @flask_app.route("/item/<int:id>/attachments", methods=["POST"])
    def upload_item_attachments(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is not None:
            abort(404)

        files = [f for f in request.files.getlist("attachments") if f and f.filename]
        if not files:
            flash("Please choose at least one file to upload.", "warning")
            return redirect(url_for("view_item", id=item.id))

        upload_label = request.form.get("attachment_label")
        saved = 0
        warnings: list[str] = []
        try:
            for file in files:
                att, warn = save_attachment(file, item.id, label=upload_label)
                if att is not None:
                    saved += 1
                if warn:
                    warnings.append(warn)
            item.updated_at = _utcnow()
            db.session.commit()
            for warn in warnings:
                flash(warn, "warning")
            if saved:
                noun = "attachment" if saved == 1 else "attachments"
                flash(f"Uploaded {saved} {noun}.", "success")
        except Exception as exc:
            db.session.rollback()
            flash(f"Error uploading files: {exc}", "danger")

        return redirect(url_for("view_item", id=item.id))

    @flask_app.route("/attachment/<int:attachment_id>/label", methods=["POST"])
    def update_attachment_label(attachment_id: int):
        attachment = db.session.get(Attachment, attachment_id)
        if attachment is None:
            abort(404)
        new_label = _clean_str(request.form.get("label"), 40)
        if new_label and new_label not in ATTACHMENT_LABELS:
            new_label = "Other"
        attachment.label = new_label
        db.session.commit()
        next_url = _safe_next_url(request.form.get("next"), url_for("view_item", id=attachment.item_id))
        return redirect(next_url)

    @flask_app.route("/delete/<int:id>", methods=["POST"])
    def delete_item(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is not None:
            abort(404)
        try:
            item.deleted_at = _utcnow()
            db.session.commit()
            flash(f"Moved “{item.display_title}” to Trash.", "success")
        except Exception as exc:
            db.session.rollback()
            flash(f"Error moving item to Trash: {exc}", "danger")
        return redirect(url_for("index"))

    @flask_app.route("/trash")
    def trash():
        deleted_items = (
            Item.query.filter(Item.deleted_at.is_not(None))
            .order_by(Item.deleted_at.desc(), Item.id.desc())
            .all()
        )
        return render_template("trash.html", items=deleted_items)

    @flask_app.route("/trash/<int:id>/restore", methods=["POST"])
    def restore_item(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is None:
            abort(404)
        item.deleted_at = None
        item.updated_at = _utcnow()
        db.session.commit()
        flash(f"Restored “{item.display_title}”.", "success")
        return redirect(url_for("trash"))

    @flask_app.route("/trash/<int:id>/purge", methods=["POST"])
    def purge_item(id: int):
        item = db.session.get(Item, id)
        if item is None or item.deleted_at is None:
            abort(404)
        title = item.display_title
        try:
            for attachment in item.attachments:
                _remove_attachment_file(attachment)
            db.session.delete(item)
            db.session.commit()
            flash(f"Permanently deleted “{title}”.", "success")
        except Exception as exc:
            db.session.rollback()
            flash(f"Error permanently deleting item: {exc}", "danger")
        return redirect(url_for("trash"))

    @flask_app.route("/attachment/<int:attachment_id>")
    def download_attachment(attachment_id: int):
        attachment = db.session.get(Attachment, attachment_id)
        if attachment is None:
            abort(404)
        inline = request.args.get("inline") == "1" and attachment.can_preview
        resp = send_from_directory(
            current_app.config["UPLOAD_FOLDER"],
            attachment.filename,
            as_attachment=not inline,
            download_name=attachment.original_filename,
        )
        resp.headers["Cache-Control"] = "private, max-age=86400"
        return resp

    @flask_app.route("/delete_attachment/<int:attachment_id>", methods=["POST"])
    def delete_attachment(attachment_id: int):
        attachment = db.session.get(Attachment, attachment_id)
        if attachment is None:
            abort(404)
        item_id = attachment.item_id
        next_url = _safe_next_url(request.form.get("next"), url_for("edit_item", id=item_id))

        try:
            _remove_attachment_file(attachment)
            db.session.delete(attachment)
            db.session.commit()
            flash("Attachment deleted.", "success")
        except Exception as exc:
            db.session.rollback()
            flash(f"Error deleting attachment: {exc}", "danger")
        return redirect(next_url)

    @flask_app.route("/delete_attachments_bulk", methods=["POST"])
    def delete_attachments_bulk():
        attachment_ids = request.form.getlist("attachment_ids")
        if not attachment_ids:
            flash("No attachments selected for deletion.", "warning")
            return redirect(request.referrer or url_for("index"))

        item_id = None
        deleted_count = 0
        try:
            for raw_id in attachment_ids:
                try:
                    aid = int(raw_id)
                except (TypeError, ValueError):
                    continue
                attachment = db.session.get(Attachment, aid)
                if attachment is not None:
                    if item_id is None:
                        item_id = attachment.item_id
                    _remove_attachment_file(attachment)
                    db.session.delete(attachment)
                    deleted_count += 1
            db.session.commit()
            if deleted_count > 0:
                noun = "attachment" if deleted_count == 1 else "attachments"
                flash(f"Deleted {deleted_count} {noun}.", "success")
            else:
                flash("No attachments were deleted.", "warning")
        except Exception as exc:
            db.session.rollback()
            flash(f"Error deleting attachments: {exc}", "danger")

        next_url = _safe_next_url(
            request.form.get("next"),
            url_for("edit_item", id=item_id) if item_id else url_for("index"),
        )
        return redirect(next_url)

    @flask_app.route("/export/csv")
    def export_csv():
        items = _active_items_query().all()
        items.sort(key=lambda i: ((i.room or "zzz").lower(), i.display_title.lower()))

        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(
            [
                "Name",
                "Model Name",
                "Manufacturer",
                "Model #",
                "Serial #",
                "Room",
                "Category",
                "Vendor",
                "Purchase Date",
                "Purchase Price",
                "Manufactured Date",
                "Warranty Expires",
                "Product URL",
                "Attachments",
                "Notes",
            ]
        )
        for item in items:
            writer.writerow(
                [
                    item.friendly_name or "",
                    item.model_name or "",
                    item.manufacturer or "",
                    item.model_number or "",
                    item.serial_number or "",
                    item.room or "",
                    item.category or "",
                    item.vendor or "",
                    item.purchase_date.isoformat() if item.purchase_date else "",
                    f"{item.purchase_price:.2f}" if item.purchase_price is not None else "",
                    item.manufactured_date.isoformat() if item.manufactured_date else "",
                    item.warranty_expires.isoformat() if item.warranty_expires else "",
                    item.product_url or "",
                    len(item.attachments),
                    item.description or "",
                ]
            )

        filename = f"home-inventory-{date.today().isoformat()}.csv"
        return Response(
            output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @flask_app.route("/report")
    def report():
        items = _active_items_query().all()
        grouped: dict[str, list[Item]] = {}
        for item in items:
            key = item.room or "Unassigned Room"
            grouped.setdefault(key, []).append(item)

        room_groups: list[dict] = []
        for room_name in sorted(grouped.keys(), key=lambda r: (r == "Unassigned Room", r.lower())):
            room_items = sorted(grouped[room_name], key=lambda i: i.display_title.lower())
            subtotal = sum(i.purchase_price for i in room_items if i.purchase_price is not None)
            room_groups.append(
                {
                    "room": room_name,
                    "entries": room_items,
                    "subtotal": subtotal,
                    "count": len(room_items),
                }
            )

        grand_total = sum(i.purchase_price for i in items if i.purchase_price is not None)
        attachment_total = sum(len(i.attachments) for i in items)
        return render_template(
            "report.html",
            room_groups=room_groups,
            total_items=len(items),
            grand_total=grand_total,
            attachment_total=attachment_total,
            generated_on=date.today(),
        )

    @flask_app.template_filter("format_date")
    def format_date(val) -> str:
        if val:
            return val.strftime("%Y-%m-%d")
        return ""

    @flask_app.template_filter("format_date_pretty")
    def format_date_pretty(val) -> str:
        if not val:
            return ""
        return val.strftime("%b %d, %Y").replace(" 0", " ")

    @flask_app.template_filter("format_price")
    def format_price(price) -> str:
        if price is not None:
            return f"${price:,.2f}"
        return ""

    @flask_app.template_filter("format_price_whole")
    def format_price_whole(price) -> str:
        if price is not None:
            if float(price).is_integer():
                return f"${int(price):,}"
            return f"${price:,.2f}"
        return ""

    @flask_app.template_filter("format_file_size")
    def format_file_size(size_bytes) -> str:
        if size_bytes is None:
            return ""
        if size_bytes < 1024:
            return f"{size_bytes} B"
        if size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        if size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

    @flask_app.template_filter("can_preview_inline")
    def can_preview_inline(filename: str | None) -> bool:
        return _file_ext(filename) in INLINE_PREVIEW_EXTENSIONS

    @flask_app.template_filter("is_image_file")
    def is_image_file(filename: str | None) -> bool:
        return _file_ext(filename) in IMAGE_THUMBNAIL_EXTENSIONS

    _configure_sqlite_engine(flask_app)
    migrate_db(flask_app)
    return flask_app


if os.environ.get("HOME_INVENTORY_SKIP_INIT_DB", "").lower() != "true":
    app = create_app()
else:
    app = None  # type: ignore[assignment]


if __name__ == "__main__":
    run_app = app or create_app()
    run_app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "5010")),
        debug=os.environ.get("FLASK_DEBUG", "False").lower() == "true",
    )
