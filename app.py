# app.py
from flask import Flask, jsonify, send_file, request
from flask_cors import CORS
from models import SessionLocal, Item, ItemChange
import io
import qrcode
import math
from sqlalchemy import text, or_
import os
import uuid
import tempfile
import pandas as pd
from datetime import datetime

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

UPLOAD_DIR = os.path.join(tempfile.gettempdir(), "qr_inventory_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

ADMIN_KEY = os.environ.get("QR_ADMIN_KEY", "VineTech942")

EXCEL_TO_FIELD = {
    "White Code": "item_id",
    "Prior 2026 White Code": "prior_2026_item_id",
    "Direct Mother Code": "direct_mother_code",
    "Original Mother Code": "original_mother_code",
    "Generation": "generation",
    "Origin": "origin",
    "Variety Name": "variety_name",
    "Variety Code": "variety_code",
    "Clone": "clone",
    "Label": "label",
    "Wood Type": "wood_type",
    "House": "house",
    "Location/Row": "location_row",
    "Row Coordinate": "row_coordinate",
    "Plant Health Status": "plant_health_status",
    "Propagation Year": "propagation_year",
    "Note": "note",
}

UPPERCASE_FIELDS = {"house", "location_row", "row_coordinate", "plant_health_status"}


def normalize_propagation_year(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    s = str(value).strip()
    if not s:
        return None
    if s.endswith(".0"):
        s = s[:-2]
    if not s.isdigit():
        return None
    return int(s)


def get_db():
    return SessionLocal()


def apply_uppercase(item: Item):
    for field in UPPERCASE_FIELDS:
        val = getattr(item, field, None)
        if isinstance(val, str):
            setattr(item, field, val.upper())


def require_admin():
    return request.headers.get("X-ADMIN-KEY", "") == ADMIN_KEY


def get_actor():
    return request.headers.get("X-ACTOR") or ("admin" if request.headers.get("X-ADMIN-KEY") else "user")


def compute_changes(item, data, fields):
    diff = {}
    for f in fields:
        if f not in data:
            continue
        old = getattr(item, f, None)
        new = data[f]
        if f == "propagation_year":
            new = normalize_propagation_year(new)
        if f in UPPERCASE_FIELDS and isinstance(new, str):
            new = new.upper()
        if old != new:
            diff[f] = {"old": old, "new": new}
    return diff


def log_change(db, item_id, action, changes=None, is_system=False):
    db.add(
        ItemChange(
            item_id=item_id,
            action=action,
            actor=get_actor(),
            changes=changes or None,
            is_system=is_system,
            changed_at=datetime.utcnow(),
        )
    )


@app.route("/")
def home():
    return "Hello, QR inventory is running!"


@app.route("/api/health")
def health_check():
    return jsonify({"status": "ok"})


@app.route("/api/items", methods=["GET"])
def get_all_items():
    db = get_db()
    try:
        items = db.query(Item).all()
        return jsonify([
            {
                "id": i.id,
                "item_id": i.item_id,
                "prior_2026_item_id": i.prior_2026_item_id,
                "direct_mother_code": i.direct_mother_code,
                "original_mother_code": i.original_mother_code,
                "generation": i.generation,
                "origin": i.origin,
                "variety_name": i.variety_name,
                "variety_code": i.variety_code,
                "clone": i.clone,
                "label": i.label,
                "wood_type": i.wood_type,
                "house": i.house,
                "location_row": i.location_row,
                "row_coordinate": i.row_coordinate,
                "plant_health_status": i.plant_health_status,
                "propagation_year": i.propagation_year,
                "note": i.note,
            }
            for i in items
        ])
    finally:
        db.close()


@app.route("/api/items/new", methods=["POST"])
def create_item():
    db = get_db()
    try:
        data = request.get_json() or {}
        item_id = (data.get("item_id") or "").strip()
        if not item_id:
            return jsonify({"error": "item_id is required"}), 400

        py_clean = normalize_propagation_year(
            data.get("propagation_year", data.get("propagationYear"))
        )

        item = Item(
            item_id=item_id,
            prior_2026_item_id=data.get("prior_2026_item_id") or "",
            direct_mother_code=data.get("direct_mother_code") or "",
            original_mother_code=data.get("original_mother_code") or "",
            generation=data.get("generation") or "",
            origin=data.get("origin") or "",
            variety_name=data.get("variety_name") or "",
            variety_code=data.get("variety_code") or "",
            clone=data.get("clone") or "",
            label=data.get("label") or "",
            wood_type=data.get("wood_type") or "",
            house=data.get("house") or "",
            location_row=data.get("location_row") or "",
            row_coordinate=data.get("row_coordinate") or "",
            plant_health_status=data.get("plant_health_status") or "",
            propagation_year=py_clean,
            note=data.get("note") or "",
        )

        apply_uppercase(item)
        db.add(item)

        # log create
        log_change(
            db,
            item_id,
            "CREATE",
            changes={k: {"old": None, "new": getattr(item, k)} for k in EXCEL_TO_FIELD.values()}
        )

        db.commit()
        db.refresh(item)

        return jsonify({"id": item.id, "item_id": item.item_id, "propagation_year": item.propagation_year}), 201

    except Exception as e:
        db.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()


@app.route("/api/items/<item_id>", methods=["GET", "PATCH", "DELETE"])
def item_detail(item_id):
    db = get_db()
    try:
        item = db.query(Item).filter_by(item_id=item_id).first()
        # 2️⃣ Fallback: try Prior 2026 White Code
        if item is None:
            item = db.query(Item).filter_by(prior_2026_item_id=item_id).first()

        if item is None:
            return jsonify({"error": "Item not found"}), 404

        if request.method == "GET":
            return jsonify({
                "id": item.id,
                "item_id": item.item_id,
                "prior_2026_item_id": item.prior_2026_item_id,
                "direct_mother_code": item.direct_mother_code,
                "original_mother_code": item.original_mother_code,
                "generation": item.generation,
                "origin": item.origin,
                "variety_name": item.variety_name,
                "variety_code": item.variety_code,
                "clone": item.clone,
                "label": item.label,
                "wood_type": item.wood_type,
                "house": item.house,
                "location_row": item.location_row,
                "row_coordinate": item.row_coordinate,
                "plant_health_status": item.plant_health_status,
                "propagation_year": item.propagation_year,
                "note": item.note,
            })

        if request.method == "PATCH":
            data = request.get_json(silent=True) or {}
            UPDATABLE_FIELDS = [
                "direct_mother_code", "original_mother_code", "generation",
                "origin", "variety_name", "variety_code", "clone",
                "label", "wood_type", "house", "location_row",
                "row_coordinate", "plant_health_status",
                "propagation_year", "note",
            ]

            diff = compute_changes(item, data, UPDATABLE_FIELDS)

            for field in UPDATABLE_FIELDS:
                if field in data:
                    val = data[field]
                    if field == "propagation_year":
                        val = normalize_propagation_year(val)
                    elif field in UPPERCASE_FIELDS and isinstance(val, str):
                        val = val.upper()
                    setattr(item, field, val)

            if diff:
                log_change(db, item_id, "UPDATE", changes=diff)

            db.commit()
            return jsonify({"message": "Item updated"})

        # DELETE
        if not require_admin():
            return jsonify({"error": "Admin key required"}), 403

        # log delete BEFORE removing
        log_change(db, item_id, "DELETE", changes=None)

        db.delete(item)
        db.commit()
        return jsonify({"message": "Deleted"})

    finally:
        db.close()


@app.route("/api/items/bulk-delete", methods=["POST"])
def bulk_delete_items():
    if not require_admin():
        return jsonify({"error": "Admin key required"}), 403

    data = request.get_json(silent=True) or {}
    item_ids = data.get("item_ids") or []
    if not isinstance(item_ids, list) or not item_ids:
        return jsonify({"error": "item_ids must be a non-empty list"}), 400

    item_ids = [str(x).strip() for x in item_ids if str(x).strip()]

    from sqlalchemy import or_

    db = get_db()
    try:
        found = (
            db.query(Item)
            .filter(
                or_(
                    Item.item_id.in_(item_ids),
                    Item.prior_2026_item_id.in_(item_ids)
                )
            )
            .all()
        )

        found_ids = [
            i.item_id if i.item_id else i.prior_2026_item_id
            for i in found
        ]

        # delete
        for i in found:
            delete_key = i.item_id if i.item_id else i.prior_2026_item_id
            log_change(db, delete_key, "DELETE")
            db.delete(i)

        db.commit()

        missing_ids = [iid for iid in item_ids if iid not in found_ids]

        return jsonify({
            "deleted_count": len(found_ids),
            "deleted_ids": found_ids,
            "missing_ids": missing_ids,
        })

    except Exception as e:
        db.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()


# ✅ History endpoint
@app.route("/api/items/<item_id>/history", methods=["GET"])
def item_history(item_id):
    db = get_db()
    try:
        rows = (
            db.query(ItemChange)
            .filter(ItemChange.item_id == item_id)
            .order_by(ItemChange.changed_at.desc())
            .all()
        )
        return jsonify([
            {
                "id": r.id,
                "item_id": r.item_id,
                "action": r.action,
                "changed_at": r.changed_at.isoformat(),
                "actor": r.actor,
                "changes": r.changes,
                "is_system": r.is_system,
            }
            for r in rows
        ])
    finally:
        db.close()


@app.route("/api/items/sql", methods=["POST"])
def query_items_sql():
    data = request.get_json(silent=True) or {}
    sql = (data.get("sql") or "").strip()
    if not sql:
        return jsonify({"error": "SQL is empty"}), 400

    upper = sql.upper()
    if not upper.startswith("SELECT"):
        return jsonify({"error": "Only SELECT queries are allowed"}), 400
    for bad in ["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE"]:
        if bad in upper:
            return jsonify({"error": "Only read-only SELECT queries are allowed"}), 400
    if " FROM ITEMS" not in upper and " FROM PUBLIC.ITEMS" not in upper:
        return jsonify({"error": "You can only query the 'items' table"}), 400

    db = get_db()
    try:
        result = db.execute(text(sql))
        return jsonify([dict(row._mapping) for row in result])
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    finally:
        db.close()


@app.route("/api/items/template-excel", methods=["GET"])
def download_template_excel():
    df = pd.DataFrame(columns=list(EXCEL_TO_FIELD.keys()))
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    buf.seek(0)
    return send_file(
        buf,
        as_attachment=True,
        download_name="items_template.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/api/items/upload-excel", methods=["POST"])
def upload_items_excel():
    """
    Upload an Excel/CSV file and either:
      - update existing rows (match by White Code = item_id)
      - insert new rows
      - or upsert (insert + update)
    The frontend sends: file, mode, token (optional).
    """
    mode = (request.form.get("mode") or "upsert").lower()
    token = (request.form.get("token") or "").strip()

    # Optional security: if you want a token, enforce it here.
    # For now we accept either correct token or admin header.
    if token and token != ADMIN_KEY and not require_admin():
        return jsonify({"error": "Invalid upload token"}), 403

    upload = request.files.get("file")
    if not upload or upload.filename == "":
        return jsonify({"error": "No Excel/CSV file uploaded"}), 400

    filename = upload.filename.lower()
    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(upload)
        else:
            # default to Excel
            df = pd.read_excel(upload)
    except Exception as e:
        return jsonify({"error": f"Failed to read file: {e}"}), 400

    if df.empty:
        return jsonify({"error": "File contains no rows"}), 400

    inserted = 0
    updated = 0
    skipped = 0

    db = get_db()
    try:
        for _, row in df.iterrows():
            raw_white = row.get("White Code")
            if pd.isna(raw_white):
                skipped += 1
                continue

            item_id = str(raw_white).strip()
            if not item_id:
                skipped += 1
                continue

            # Build data from Excel columns → model fields
            row_data = {}
            for excel_col, field_name in EXCEL_TO_FIELD.items():
                if field_name == "item_id":
                    continue  # handled above
                if excel_col not in df.columns:
                    continue

                value = row.get(excel_col)
                if pd.isna(value):
                    value = None

                if field_name == "propagation_year":
                    value = normalize_propagation_year(value)

                row_data[field_name] = value

            item = db.query(Item).filter_by(item_id=item_id).first()

            # No existing row
            if item is None:
                item = Item(item_id=item_id, **row_data)
                apply_uppercase(item)
                db.add(item)
                    # log create
                log_change(
                    db,
                    item_id,
                    "CREATE",
                    changes={
                        k: {"old": None, "new": getattr(item, k)}
                        for k in EXCEL_TO_FIELD.values()
                        if k != "item_id"
                    },
                    is_system=True,
                )
                inserted += 1
                continue

            # Existing row
            update_data = {k: v for k, v in row_data.items() if v is not None}
            if not update_data:
                skipped += 1
                continue
            fields = [
                "direct_mother_code",
                "original_mother_code",
                "generation",
                "origin",
                "variety_name",
                "variety_code",
                "clone",
                "label",
                "wood_type",
                "house",
                "location_row",
                "row_coordinate",
                "plant_health_status",
                "propagation_year",
                "note",
            ]
            diff = compute_changes(item, update_data, fields)

            for f in fields:
                if f in update_data:
                    val = update_data[f]
                    if f == "propagation_year":
                        val = normalize_propagation_year(val)
                    elif f in UPPERCASE_FIELDS and isinstance(val, str):
                        val = val.upper()
                    setattr(item, f, val)

            if diff:
                log_change(db, item_id, "UPDATE", changes=diff, is_system=True)
                updated += 1
            else:
                skipped += 1

        db.commit()
        return jsonify(
            {
                "mode": mode,
                "inserted": inserted,
                "updated": updated,
                "skipped": skipped,
            }
        )
    except Exception as e:
        db.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()



@app.route("/api/items/<item_id>/qrcode", methods=["GET"])
def get_item_qrcode(item_id):
    img = qrcode.make(item_id)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
