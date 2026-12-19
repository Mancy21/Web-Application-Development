"""REST API controllers for Donation Inventory Tracker."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .config import EXPIRY_URGENT_DAYS, EXPIRY_WARNING_DAYS, SESSION_TTL_HOURS
from .db import generate_batch_code, get_connection, transaction, utc_now_iso
from .pdf_utils import SimplePDF
from .security import (
    VALID_ROLES,
    generate_session_token,
    hash_password,
    hash_token,
    role_allowed,
    sanitize_donor_for_role,
    verify_password,
)
from .validators import (
    CATEGORIES,
    CONDITIONS,
    WASH_STATUSES,
    WISHLIST_PRIORITIES,
    ValidationError,
    clean_str,
    is_item_dispatch_eligible,
    parse_iso_date,
    parse_positive_float,
    validate_donor_payload,
    validate_email,
    validate_item_payload,
    validate_phone,
)


class APIError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _days_until(date_str: str | None, today: date | None = None) -> int | None:
    if not date_str:
        return None
    today = today or date.today()
    try:
        target = datetime.strptime(date_str, "%Y-%m-%d").date()
        return (target - today).days
    except ValueError:
        return None


def _compute_thresholds_map(conn: sqlite3.Connection) -> dict[tuple[str, str], float]:
    rows = conn.execute("SELECT category, item_name, min_quantity FROM stock_thresholds").fetchall()
    return {(r["category"], r["item_name"].strip().lower()): float(r["min_quantity"]) for r in rows}


def _enrich_item(
    row_dict: dict[str, Any],
    thresholds_map: dict[tuple[str, str], float],
    totals_by_key: dict[tuple[str, str], float],
    role: str,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    item = dict(row_dict)
    days_left = _days_until(item.get("expiry_date"), today) if item.get("category") == "groceries" else None
    item["days_until_expiry"] = days_left

    if days_left is None:
        expiry_status = "none"
    elif days_left < 0:
        expiry_status = "expired"
    elif days_left <= EXPIRY_URGENT_DAYS:
        expiry_status = "urgent_14"
    elif days_left <= EXPIRY_WARNING_DAYS:
        expiry_status = "warning_30"
    else:
        expiry_status = "ok"
    item["expiry_status"] = expiry_status

    key = (item["category"], item["name"].strip().lower())
    effective_threshold = max(float(item.get("min_threshold") or 0), float(thresholds_map.get(key, 0)))
    total_available_for_item = float(totals_by_key.get(key, item["quantity_available"]))
    item["effective_threshold"] = effective_threshold
    item["aggregate_available"] = round(total_available_for_item, 2)
    item["is_low_stock"] = bool(
        effective_threshold > 0
        and (item.get("is_staple") or key in thresholds_map or float(item.get("min_threshold") or 0) > 0)
        and total_available_for_item < effective_threshold
    )

    eligible, reason = is_item_dispatch_eligible(item, today)
    item["dispatch_eligible"] = eligible
    item["dispatch_block_reason"] = reason

    # Restrict donor contact details on item records for non-admins
    if role != "admin":
        item.pop("donor_phone", None)
        item.pop("donor_email", None)
        if item.get("donor_name") and item.get("donor_is_anonymous"):
            item["donor_name"] = "Anonymous Walk-In"
    return item


def _load_enriched_items(conn: sqlite3.Connection, role: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT i.*,
               d.receipt_number,
               dr.name AS donor_name,
               dr.phone AS donor_phone,
               dr.email AS donor_email,
               dr.is_anonymous AS donor_is_anonymous
        FROM inventory_items i
        LEFT JOIN donations d ON d.id = i.donation_id
        LEFT JOIN donors dr ON dr.id = d.donor_id
        ORDER BY i.created_at DESC, i.id DESC
        """
    ).fetchall()
    thresholds_map = _compute_thresholds_map(conn)
    totals_by_key: dict[tuple[str, str], float] = {}
    today = date.today()
    for r in rows:
        # Only count usable, non-expired, non-damaged stock toward low-stock threshold math
        ok, _ = is_item_dispatch_eligible(dict(r), today)
        key = (r["category"], r["name"].strip().lower())
        totals_by_key.setdefault(key, 0.0)
        if ok:
            totals_by_key[key] += float(r["quantity_available"])
    return [_enrich_item(dict(r), thresholds_map, totals_by_key, role, today) for r in rows]


def _next_sequence_code(conn: sqlite3.Connection, table: str, column: str, prefix: str) -> str:
    year = date.today().year
    like_pat = f"{prefix}-{year}-%"
    row = conn.execute(
        f"SELECT {column} FROM {table} WHERE {column} LIKE ? ORDER BY id DESC LIMIT 1",
        (like_pat,),
    ).fetchone()
    if row:
        try:
            seq = int(str(row[0]).rsplit("-", 1)[-1]) + 1
        except ValueError:
            seq = 1
    else:
        seq = 1
    return f"{prefix}-{year}-{seq:04d}"


def _require_auth(user: dict[str, Any] | None) -> dict[str, Any]:
    if not user:
        raise APIError(401, "Authentication required. Please sign in.")
    return user


def _require_role(user: dict[str, Any] | None, allowed: set[str] | tuple[str, ...]) -> dict[str, Any]:
    u = _require_auth(user)
    if not role_allowed(u.get("role"), allowed):
        raise APIError(403, "You do not have permission to perform this action.")
    return u


# ---------------------------------------------------------------------------
# Auth & Session helpers
# ---------------------------------------------------------------------------

def get_user_by_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = hash_token(token)
    now = utc_now_iso()
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.role, u.shelter_id, u.active,
                   s.name AS shelter_name, sess.expires_at
            FROM sessions sess
            JOIN users u ON u.id = sess.user_id
            LEFT JOIN shelters s ON s.id = u.shelter_id
            WHERE sess.token_hash = ? AND u.active = 1
            """,
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] <= now:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
        return {
            "id": row["id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "role": row["role"],
            "shelter_id": row["shelter_id"],
            "shelter_name": row["shelter_name"],
        }
    finally:
        conn.close()


def handle_login(payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    email = clean_str(payload.get("email"), "Email", required=True, max_len=160).lower()
    password = str(payload.get("password") or "")
    if not password:
        raise APIError(400, "Password is required.")

    conn = get_connection()
    try:
        user = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.password_hash, u.role, u.shelter_id, u.active,
                   s.name AS shelter_name
            FROM users u
            LEFT JOIN shelters s ON s.id = u.shelter_id
            WHERE lower(u.email) = ?
            """,
            (email,),
        ).fetchone()
        if not user or not user["active"] or not verify_password(password, user["password_hash"]):
            raise APIError(401, "Invalid email or password.")

        raw_token = generate_session_token()
        token_hash = hash_token(raw_token)
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        expires_dt = now_dt + timedelta(hours=SESSION_TTL_HOURS)
        conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ?",
            (now_dt.isoformat(),),
        )
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user["id"], now_dt.isoformat(), expires_dt.isoformat()),
        )
        user_payload = {
            "id": user["id"],
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"],
            "shelter_id": user["shelter_id"],
            "shelter_name": user["shelter_name"],
        }
        return {"user": user_payload, "token": raw_token, "expires_at": expires_dt.isoformat()}, raw_token
    finally:
        conn.close()


def handle_logout(token: str | None) -> dict[str, Any]:
    if token:
        conn = get_connection()
        try:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        finally:
            conn.close()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Main API dispatcher returning (status, content_type, body, extra_headers)
# ---------------------------------------------------------------------------

def _json_resp(data: Any, status: int = 200, headers: dict[str, str] | None = None):
    return status, "application/json; charset=utf-8", data, headers or {}


def _bytes_resp(data: bytes, content_type: str, filename: str, status: int = 200):
    return (
        status,
        content_type,
        data,
        {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


def dispatch_api(
    method: str,
    path: str,
    query: dict[str, list[str]],
    body: dict[str, Any],
    user: dict[str, Any] | None,
    raw_token: str | None = None,
) -> tuple[int, str, Any, dict[str, str]]:
    """Route an API request and return (status, content_type, payload_or_bytes, headers)."""
    def qp(name: str, default: str = "") -> str:
        vals = query.get(name)
        return vals[0].strip() if vals else default

    try:
        # Public health check
        if method == "GET" and path == "/api/health":
            return _json_resp({"status": "ok", "timestamp": utc_now_iso()})

        # Auth routes
        if method == "POST" and path == "/api/auth/login":
            data, token = handle_login(body)
            return _json_resp(data, 200, {"_set_session_cookie": token})
        if method == "POST" and path == "/api/auth/logout":
            res = handle_logout(raw_token)
            return _json_resp(res, 200, {"_clear_session_cookie": "1"})
        if method == "GET" and path == "/api/auth/me":
            u = _require_auth(user)
            return _json_resp({"user": u})

        # Dashboard summary
        if method == "GET" and path == "/api/dashboard":
            u = _require_auth(user)
            return _json_resp(_get_dashboard(u))

        # Users management (Admin only)
        if path == "/api/users" and method == "GET":
            _require_role(user, {"admin"})
            return _json_resp({"users": _list_users()})
        if path == "/api/users" and method == "POST":
            _require_role(user, {"admin"})
            return _json_resp({"user": _create_user(body)}, 201)
        if path.startswith("/api/users/") and method == "PATCH":
            _require_role(user, {"admin"})
            user_id = _parse_id(path.split("/")[3])
            return _json_resp({"user": _update_user(user_id, body)})

        # Donations intake & receipts
        if path == "/api/donations" and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            return _json_resp(_create_donation(body, u), 201)
        if path == "/api/donations" and method == "GET":
            u = _require_role(user, {"admin", "staff"})
            return _json_resp({"donations": _list_donations(u)})
        if path.startswith("/api/donations/") and path.endswith("/receipt.pdf") and method == "GET":
            u = _require_role(user, {"admin", "staff"})
            donation_id = _parse_id(path.split("/")[3])
            pdf_bytes, filename = _build_donor_receipt_pdf(donation_id, u)
            return _bytes_resp(pdf_bytes, "application/pdf", filename)
        if path.startswith("/api/donations/") and method == "GET":
            u = _require_role(user, {"admin", "staff"})
            donation_id = _parse_id(path.split("/")[3])
            return _json_resp(_get_donation_detail(donation_id, u))

        # Donors directory (PII masked for non-admins)
        if path == "/api/donors" and method == "GET":
            u = _require_role(user, {"admin", "staff"})
            return _json_resp({"donors": _list_donors(u)})

        # Inventory & Alerts
        if path == "/api/inventory" and method == "GET":
            u = _require_role(user, {"admin", "staff", "shelter"})
            return _json_resp(_list_inventory(u, qp))
        if path == "/api/inventory/alerts" and method == "GET":
            u = _require_role(user, {"admin", "staff"})
            return _json_resp(_get_alerts(u))
        if path.startswith("/api/inventory/") and path.endswith("/condition") and method == "PATCH":
            u = _require_role(user, {"admin", "staff"})
            item_id = _parse_id(path.split("/")[3])
            return _json_resp({"item": _update_item_condition(item_id, body, u)})
        if path.startswith("/api/inventory/") and path.endswith("/writeoff") and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            item_id = _parse_id(path.split("/")[3])
            return _json_resp({"item": _writeoff_item(item_id, body, u)})

        # Low-stock thresholds (Admin writes, Staff reads)
        if path == "/api/thresholds" and method == "GET":
            _require_role(user, {"admin", "staff"})
            return _json_resp({"thresholds": _list_thresholds()})
        if path == "/api/thresholds" and method == "POST":
            u = _require_role(user, {"admin"})
            return _json_resp({"threshold": _upsert_threshold(body, u)})
        if path.startswith("/api/thresholds/") and method == "DELETE":
            _require_role(user, {"admin"})
            th_id = _parse_id(path.split("/")[3])
            return _json_resp(_delete_threshold(th_id))

        # Shelters
        if path == "/api/shelters" and method == "GET":
            u = _require_auth(user)
            return _json_resp({"shelters": _list_shelters(u)})
        if path == "/api/shelters" and method == "POST":
            _require_role(user, {"admin"})
            return _json_resp({"shelter": _create_shelter(body)}, 201)
        if path.startswith("/api/shelters/") and method == "PATCH":
            _require_role(user, {"admin"})
            shelter_id = _parse_id(path.split("/")[3])
            return _json_resp({"shelter": _update_shelter(shelter_id, body)})

        # Wishlists
        if path == "/api/wishlists" and method == "GET":
            u = _require_auth(user)
            return _json_resp({"wishlists": _list_wishlists(u, qp("shelter_id"), qp("status"))})
        if path == "/api/wishlists" and method == "POST":
            u = _require_role(user, {"admin", "staff", "shelter"})
            return _json_resp({"wishlist": _create_wishlist(body, u)}, 201)
        if path.startswith("/api/wishlists/") and method == "PATCH":
            u = _require_role(user, {"admin", "staff", "shelter"})
            wl_id = _parse_id(path.split("/")[3])
            return _json_resp({"wishlist": _update_wishlist(wl_id, body, u)})

        # Outbound Dispatches & Proof of Delivery
        if path == "/api/dispatches" and method == "GET":
            u = _require_auth(user)
            return _json_resp({"dispatches": _list_dispatches(u, qp("status"))})
        if path == "/api/dispatches" and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            return _json_resp({"dispatch": _create_dispatch(body, u)}, 201)
        if path.startswith("/api/dispatches/") and path.endswith("/manifest.pdf") and method == "GET":
            u = _require_auth(user)
            dsp_id = _parse_id(path.split("/")[3])
            pdf_bytes, filename = _build_manifest_pdf(dsp_id, u)
            return _bytes_resp(pdf_bytes, "application/pdf", filename)
        if path.startswith("/api/dispatches/") and path.endswith("/approve") and method == "POST":
            u = _require_role(user, {"admin"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _transition_dispatch_approval(dsp_id, True, body, u)})
        if path.startswith("/api/dispatches/") and path.endswith("/reject") and method == "POST":
            u = _require_role(user, {"admin"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _transition_dispatch_approval(dsp_id, False, body, u)})
        if path.startswith("/api/dispatches/") and path.endswith("/cancel") and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _cancel_dispatch(dsp_id, u)})
        if path.startswith("/api/dispatches/") and path.endswith("/pack") and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _pack_dispatch(dsp_id, body, u)})
        if path.startswith("/api/dispatches/") and path.endswith("/deliver") and method == "POST":
            u = _require_role(user, {"admin", "staff"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _deliver_dispatch(dsp_id, body, u)})
        if path.startswith("/api/dispatches/") and path.endswith("/confirm") and method == "POST":
            u = _require_role(user, {"admin", "shelter"})
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _confirm_dispatch(dsp_id, body, u)})
        if path.startswith("/api/dispatches/") and method == "GET":
            u = _require_auth(user)
            dsp_id = _parse_id(path.split("/")[3])
            return _json_resp({"dispatch": _get_dispatch_detail(dsp_id, u)})

        # Immutable Audit Log (Admin only)
        if path == "/api/transactions" and method == "GET":
            _require_role(user, {"admin"})
            return _json_resp({"transactions": _list_transactions(qp("tx_type"), qp("q"))})

        # Impact Reports & CSV/PDF Exports
        if path == "/api/reports/impact" and method == "GET":
            _require_role(user, {"admin", "staff"})
            return _json_resp(_build_impact_report(qp("from"), qp("to")))
        if path == "/api/reports/impact.csv" and method == "GET":
            _require_role(user, {"admin", "staff"})
            csv_bytes, filename = _build_impact_csv(qp("from"), qp("to"))
            return _bytes_resp(csv_bytes, "text/csv; charset=utf-8", filename)
        if path == "/api/reports/impact.pdf" and method == "GET":
            _require_role(user, {"admin", "staff"})
            pdf_bytes, filename = _build_impact_pdf(qp("from"), qp("to"))
            return _bytes_resp(pdf_bytes, "application/pdf", filename)

        raise APIError(404, f"API endpoint not found: {method} {path}")
    except ValidationError as exc:
        return _json_resp({"error": str(exc)}, 400)
    except APIError as exc:
        return _json_resp({"error": exc.message}, exc.status)
    except sqlite3.IntegrityError as exc:
        return _json_resp({"error": f"Data integrity violation: {exc}"}, 409)


def _parse_id(raw: str) -> int:
    try:
        val = int(raw)
        if val <= 0:
            raise ValueError()
        return val
    except ValueError as exc:
        raise APIError(400, "Invalid record ID.") from exc


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

def _get_dashboard(u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        role = u["role"]
        items = _load_enriched_items(conn, role)
        usable_items = [i for i in items if i["dispatch_eligible"]]
        exp_14 = [i for i in items if i["expiry_status"] in {"urgent_14", "expired"} and i["quantity_available"] > 0]
        exp_30 = [i for i in items if i["expiry_status"] == "warning_30" and i["quantity_available"] > 0]
        low_stock_keys = set()
        low_stock = []
        for i in items:
            if i["is_low_stock"]:
                k = (i["category"], i["name"].lower())
                if k not in low_stock_keys:
                    low_stock_keys.add(k)
                    low_stock.append(i)
        needs_wash = [i for i in items if i["category"] == "clothes" and i["wash_status"] == "Needs Washing" and i["quantity_available"] > 0]

        cat_summary: dict[str, dict[str, Any]] = {
            "groceries": {"batches": 0, "units": 0.0},
            "clothes": {"batches": 0, "units": 0.0},
            "books": {"batches": 0, "units": 0.0},
        }
        for i in items:
            if i["quantity_available"] > 0:
                cat_summary[i["category"]]["batches"] += 1
                cat_summary[i["category"]]["units"] = round(cat_summary[i["category"]]["units"] + float(i["quantity_available"]), 2)

        if role == "shelter" and u.get("shelter_id"):
            pending_dispatches = conn.execute(
                "SELECT COUNT(*) FROM dispatches WHERE shelter_id = ? AND status IN ('approved','packed','delivered')",
                (u["shelter_id"],),
            ).fetchone()[0]
            open_wishlists = conn.execute(
                "SELECT COUNT(*) FROM wishlists WHERE shelter_id = ? AND status = 'open'",
                (u["shelter_id"],),
            ).fetchone()[0]
            recent_dispatches = _rows_to_dicts(
                conn.execute(
                    """
                    SELECT d.*, s.name AS shelter_name
                    FROM dispatches d JOIN shelters s ON s.id = d.shelter_id
                    WHERE d.shelter_id = ?
                    ORDER BY d.updated_at DESC LIMIT 5
                    """,
                    (u["shelter_id"],),
                ).fetchall()
            )
            return {
                "role": role,
                "kpis": {
                    "available_batches": len(usable_items),
                    "active_dispatches": pending_dispatches,
                    "open_wishlists": open_wishlists,
                    "senior_friendly_batches": len([i for i in usable_items if i["senior_friendly"]]),
                },
                "category_summary": cat_summary,
                "recent_dispatches": recent_dispatches,
                "alerts": {"expiring_14": [], "expiring_30": [], "low_stock": [], "needs_wash": []},
                "recent_transactions": [],
            }

        pending_approvals = conn.execute("SELECT COUNT(*) FROM dispatches WHERE status = 'pending_approval'").fetchone()[0]
        total_shelters = conn.execute("SELECT COUNT(*) FROM shelters WHERE active = 1").fetchone()[0]
        open_wishlists = conn.execute("SELECT COUNT(*) FROM wishlists WHERE status = 'open'").fetchone()[0]
        recent_dispatches = _rows_to_dicts(
            conn.execute(
                """
                SELECT d.id, d.manifest_number, d.status, d.delivery_date, d.created_at, s.name AS shelter_name
                FROM dispatches d JOIN shelters s ON s.id = d.shelter_id
                ORDER BY d.updated_at DESC LIMIT 5
                """
            ).fetchall()
        )
        recent_tx = (
            _rows_to_dicts(conn.execute("SELECT * FROM transactions ORDER BY id DESC LIMIT 8").fetchall())
            if role == "admin"
            else []
        )

        return {
            "role": role,
            "kpis": {
                "total_batches": len([i for i in items if i["quantity_available"] > 0]),
                "total_units_available": round(sum(float(i["quantity_available"]) for i in items), 2),
                "expiring_soon": len(exp_14) + len(exp_30),
                "low_stock_count": len(low_stock),
                "pending_approvals": pending_approvals,
                "active_shelters": total_shelters,
                "open_wishlists": open_wishlists,
                "needs_washing_count": len(needs_wash),
            },
            "category_summary": cat_summary,
            "alerts": {
                "expiring_14": exp_14[:6],
                "expiring_30": exp_30[:6],
                "low_stock": low_stock[:6],
                "needs_wash": needs_wash[:6],
            },
            "recent_dispatches": recent_dispatches,
            "recent_transactions": recent_tx,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Users (Admin)
# ---------------------------------------------------------------------------

def _list_users() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.role, u.shelter_id, u.active, u.created_at,
                   s.name AS shelter_name
            FROM users u
            LEFT JOIN shelters s ON s.id = u.shelter_id
            ORDER BY u.id ASC
            """
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def _create_user(payload: dict[str, Any]) -> dict[str, Any]:
    full_name = clean_str(payload.get("full_name"), "Full name", required=True, max_len=120)
    email = validate_email(payload.get("email"), required=True).lower()
    password = str(payload.get("password") or "")
    if len(password) < 6:
        raise ValidationError("Password must be at least 6 characters long.")
    role = clean_str(payload.get("role"), "Role", required=True).lower()
    if role not in VALID_ROLES:
        raise ValidationError("Role must be admin, staff, or shelter.")
    shelter_id = payload.get("shelter_id")
    if role == "shelter":
        if not shelter_id:
            raise ValidationError("Shelter Representatives must be linked to a shelter partner.")
        shelter_id = int(shelter_id)
    else:
        shelter_id = None

    pw_hash = hash_password(password)
    now = utc_now_iso()
    conn = get_connection()
    try:
        if shelter_id is not None:
            exists = conn.execute("SELECT 1 FROM shelters WHERE id = ?", (shelter_id,)).fetchone()
            if not exists:
                raise ValidationError("Selected shelter does not exist.")
        conn.execute(
            """
            INSERT INTO users (full_name, email, password_hash, role, shelter_id, active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (full_name, email, pw_hash, role, shelter_id, now),
        )
        uid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        row = conn.execute(
            "SELECT u.id, u.full_name, u.email, u.role, u.shelter_id, u.active, u.created_at, s.name AS shelter_name "
            "FROM users u LEFT JOIN shelters s ON s.id = u.shelter_id WHERE u.id = ?",
            (uid,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _update_user(user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise APIError(404, "User not found.")
        active = int(bool(payload["active"])) if "active" in payload else row["active"]
        role = clean_str(payload.get("role", row["role"]), "Role", required=True).lower()
        if role not in VALID_ROLES:
            raise ValidationError("Role must be admin, staff, or shelter.")
        conn.execute("UPDATE users SET active = ?, role = ? WHERE id = ?", (active, role, user_id))
        if active == 0:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        updated = conn.execute(
            "SELECT u.id, u.full_name, u.email, u.role, u.shelter_id, u.active, u.created_at, s.name AS shelter_name "
            "FROM users u LEFT JOIN shelters s ON s.id = u.shelter_id WHERE u.id = ?",
            (user_id,),
        ).fetchone()
        return dict(updated)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Donations & Donors
# ---------------------------------------------------------------------------

def _create_donation(payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    donor_data = validate_donor_payload(payload.get("donor") or {})
    donation_date = parse_iso_date(payload.get("donation_date") or date.today().isoformat(), "Donation date", required=True)
    collection_drive = clean_str(payload.get("collection_drive"), "Collection drive", required=False, max_len=120) or "General Walk-In"
    notes = clean_str(payload.get("notes"), "Notes", required=False, max_len=500)
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        raise ValidationError("Add at least one donated item to log this donation.")
    if len(raw_items) > 50:
        raise ValidationError("A single donation intake can contain at most 50 item lines.")

    today = date.today()
    validated_items = [validate_item_payload(it, today=today) for it in raw_items]
    now = utc_now_iso()

    conn = get_connection()
    try:
        with transaction(conn):
            # Reuse existing anonymous record or matching non-anonymous donor by email/name
            if donor_data["is_anonymous"]:
                anon = conn.execute("SELECT id FROM donors WHERE is_anonymous = 1 LIMIT 1").fetchone()
                if anon:
                    donor_id = anon["id"]
                else:
                    conn.execute(
                        "INSERT INTO donors (name, phone, email, is_anonymous, created_at) VALUES (?, '', '', 1, ?)",
                        (donor_data["name"], now),
                    )
                    donor_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            else:
                existing_donor = None
                if donor_data["email"]:
                    existing_donor = conn.execute(
                        "SELECT id FROM donors WHERE is_anonymous = 0 AND lower(email) = ? LIMIT 1",
                        (donor_data["email"].lower(),),
                    ).fetchone()
                if existing_donor:
                    donor_id = existing_donor["id"]
                    conn.execute(
                        "UPDATE donors SET name = ?, phone = COALESCE(NULLIF(?, ''), phone) WHERE id = ?",
                        (donor_data["name"], donor_data["phone"], donor_id),
                    )
                else:
                    conn.execute(
                        "INSERT INTO donors (name, phone, email, is_anonymous, created_at) VALUES (?, ?, ?, 0, ?)",
                        (donor_data["name"], donor_data["phone"], donor_data["email"], now),
                    )
                    donor_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            receipt_number = _next_sequence_code(conn, "donations", "receipt_number", "REC")
            conn.execute(
                """
                INSERT INTO donations (
                    receipt_number, donor_id, donation_date, collection_drive, notes, logged_by_user_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (receipt_number, donor_id, donation_date, collection_drive, notes, u["id"], now),
            )
            donation_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            created_items = []
            used_codes: set[str] = set()
            for item in validated_items:
                batch_code = item["batch_code"] or generate_batch_code(item["category"], conn)
                if batch_code in used_codes:
                    raise ValidationError(f"Duplicate batch code '{batch_code}' in the same intake.")
                used_codes.add(batch_code)

                exists_code = conn.execute(
                    "SELECT 1 FROM inventory_items WHERE batch_code = ?",
                    (batch_code,),
                ).fetchone()
                if exists_code:
                    raise ValidationError(f"Batch code '{batch_code}' already exists in inventory.")

                conn.execute(
                    """
                    INSERT INTO inventory_items (
                        donation_id, batch_code, category, name, quantity_received, quantity_available,
                        unit, storage_location, condition, min_threshold, expiry_date, is_staple,
                        clothing_size, clothing_gender, wash_status, senior_friendly,
                        book_language, book_genre, large_print, notes, received_date, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        donation_id, batch_code, item["category"], item["name"],
                        item["quantity"], item["quantity"], item["unit"], item["storage_location"],
                        item["condition"], item["min_threshold"], item["expiry_date"], item["is_staple"],
                        item["clothing_size"], item["clothing_gender"], item["wash_status"], item["senior_friendly"],
                        item["book_language"], item["book_genre"], item["large_print"], item["notes"],
                        donation_date, now, now,
                    ),
                )
                item_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                conn.execute(
                    """
                    INSERT INTO transactions (
                        tx_type, inventory_item_id, batch_code, item_name, category,
                        quantity_change, quantity_after, unit, reference_type, reference_id,
                        reference_code, actor_user_id, actor_name, reason, created_at
                    ) VALUES ('IN', ?, ?, ?, ?, ?, ?, ?, 'donation', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id, batch_code, item["name"], item["category"],
                        item["quantity"], item["quantity"], item["unit"], donation_id,
                        receipt_number, u["id"], u["full_name"], f"Intake ({collection_drive})", now,
                    ),
                )
                created_items.append({"id": item_id, "batch_code": batch_code, "name": item["name"], "quantity": item["quantity"], "unit": item["unit"]})

        return _get_donation_detail(donation_id, u)
    finally:
        conn.close()


def _list_donations(u: dict[str, Any]) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT d.*, dr.name AS donor_name, dr.phone AS donor_phone, dr.email AS donor_email,
                   dr.is_anonymous AS donor_is_anonymous,
                   usr.full_name AS logged_by_name,
                   COUNT(i.id) AS item_lines,
                   COALESCE(SUM(i.quantity_received), 0) AS total_quantity
            FROM donations d
            JOIN donors dr ON dr.id = d.donor_id
            LEFT JOIN users usr ON usr.id = d.logged_by_user_id
            LEFT JOIN inventory_items i ON i.donation_id = d.id
            GROUP BY d.id
            ORDER BY d.donation_date DESC, d.id DESC
            """
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            if u["role"] != "admin":
                d["donor_phone"] = "Restricted (Admin only)" if d.get("donor_phone") else ""
                d["donor_email"] = "Restricted (Admin only)" if d.get("donor_email") else ""
            results.append(d)
        return results
    finally:
        conn.close()


def _get_donation_detail(donation_id: int, u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT d.*, dr.name AS donor_name, dr.phone AS donor_phone, dr.email AS donor_email,
                   dr.is_anonymous AS donor_is_anonymous,
                   usr.full_name AS logged_by_name
            FROM donations d
            JOIN donors dr ON dr.id = d.donor_id
            LEFT JOIN users usr ON usr.id = d.logged_by_user_id
            WHERE d.id = ?
            """,
            (donation_id,),
        ).fetchone()
        if not row:
            raise APIError(404, "Donation receipt not found.")
        donation = dict(row)
        if u["role"] != "admin":
            donation["donor_phone"] = "Restricted (Admin only)" if donation.get("donor_phone") else ""
            donation["donor_email"] = "Restricted (Admin only)" if donation.get("donor_email") else ""
        items = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM inventory_items WHERE donation_id = ? ORDER BY id ASC",
                (donation_id,),
            ).fetchall()
        )
        return {"donation": donation, "items": items}
    finally:
        conn.close()


def _list_donors(u: dict[str, Any]) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT dr.*,
                   COUNT(DISTINCT d.id) AS donation_count,
                   MAX(d.donation_date) AS last_donation_date,
                   COALESCE(SUM(i.quantity_received), 0) AS total_units_donated
            FROM donors dr
            LEFT JOIN donations d ON d.donor_id = dr.id
            LEFT JOIN inventory_items i ON i.donation_id = d.id
            GROUP BY dr.id
            ORDER BY dr.is_anonymous ASC, last_donation_date DESC, dr.name ASC
            """
        ).fetchall()
        return [sanitize_donor_for_role(dict(r), u["role"]) for r in rows]
    finally:
        conn.close()


def _build_donor_receipt_pdf(donation_id: int, u: dict[str, Any]) -> tuple[bytes, str]:
    detail = _get_donation_detail(donation_id, u)
    d = detail["donation"]
    items = detail["items"]

    pdf = SimplePDF(
        title="Donation Acknowledgment Receipt",
        subtitle=f"Receipt No: {d['receipt_number']}  |  Issued: {d['donation_date']}",
        footer_note="Donation Inventory Tracker - Thank you for supporting local shelters & old-age homes",
    )
    pdf.add_kv_grid(
        [
            ("Donor Name", d["donor_name"]),
            ("Donation Date", d["donation_date"]),
            ("Contact Phone", d.get("donor_phone") or ("Anonymous" if d["donor_is_anonymous"] else "-")),
            ("Contact Email", d.get("donor_email") or ("Anonymous" if d["donor_is_anonymous"] else "-")),
            ("Collection Drive", d["collection_drive"]),
            ("Logged By", d.get("logged_by_name") or "Staff"),
        ],
        cols=2,
    )
    pdf.add_section_title("Donated Items Summary")
    table_rows = []
    for it in items:
        details = []
        if it["category"] == "groceries" and it.get("expiry_date"):
            details.append(f"Exp: {it['expiry_date']}")
        elif it["category"] == "clothes":
            details.append(f"{it.get('clothing_size','')} / {it.get('clothing_gender','')} / {it.get('wash_status','')}")
        elif it["category"] == "books":
            lp = " Large-Print" if it.get("large_print") else ""
            details.append(f"{it.get('book_language','')} / {it.get('book_genre','')}{lp}")
        table_rows.append(
            [
                it["batch_code"],
                it["name"],
                it["category"].capitalize(),
                f"{it['quantity_received']:g} {it['unit']}",
                "; ".join(details) or it["condition"],
                it["storage_location"],
            ]
        )
    pdf.add_table(
        ["Batch Code", "Item", "Category", "Qty", "Category Details", "Shelf Location"],
        table_rows,
        [1.5, 2.0, 0.9, 0.9, 2.0, 1.5],
    )
    if d.get("notes"):
        pdf.add_section_title("Notes")
        pdf.add_paragraph(d["notes"])
    pdf.add_paragraph(
        "This acknowledgment confirms the physical receipt of the in-kind items listed above "
        "for redistribution to partner shelters and senior care homes. No cash value is assigned."
    )
    pdf.add_signature_block(["Received By (Volunteer / Staff)", "Organization Stamp / Authorized Sign"])
    return pdf.render(), f"{d['receipt_number']}.pdf"


# ---------------------------------------------------------------------------
# Inventory, Search/Filters, Conditions, Write-offs, Thresholds
# ---------------------------------------------------------------------------

def _list_inventory(u: dict[str, Any], qp) -> dict[str, Any]:
    conn = get_connection()
    try:
        items = _load_enriched_items(conn, u["role"])
        category = qp("category").lower()
        condition = qp("condition").lower()
        suitability = qp("suitability").lower()
        alert = qp("alert").lower()
        search = qp("q").lower()
        include_empty = qp("include_empty").lower() == "true"

        filtered = []
        for it in items:
            # Shelter reps see only usable, in-stock inventory
            if u["role"] == "shelter" and not it["dispatch_eligible"]:
                continue
            if not include_empty and it["quantity_available"] <= 0:
                continue
            if category and it["category"] != category:
                continue
            if condition and it["condition"] != condition:
                continue
            if suitability == "senior_friendly" and not it["senior_friendly"]:
                continue
            if suitability == "large_print" and not it["large_print"]:
                continue
            if suitability == "regional_language" and not (
                it["category"] == "books" and (it.get("book_language") or "").lower() not in {"", "english"}
            ):
                continue
            if suitability == "wash_ready" and not (
                it["category"] == "clothes" and it.get("wash_status") == "Washed & Ready"
            ):
                continue
            if suitability == "staple" and not it["is_staple"]:
                continue
            if suitability == "dispatch_ready" and not it["dispatch_eligible"]:
                continue
            if alert == "expiring_14" and it["expiry_status"] != "urgent_14":
                continue
            if alert == "expiring_30" and it["expiry_status"] not in {"urgent_14", "warning_30"}:
                continue
            if alert == "expired" and it["expiry_status"] != "expired":
                continue
            if alert == "low_stock" and not it["is_low_stock"]:
                continue
            if alert == "needs_washing" and not (it["category"] == "clothes" and it.get("wash_status") == "Needs Washing"):
                continue
            if search:
                hay = " ".join(
                    str(it.get(k) or "")
                    for k in ("name", "batch_code", "storage_location", "category", "book_language", "book_genre", "clothing_size", "clothing_gender", "donor_name", "notes")
                ).lower()
                if search not in hay:
                    continue
            filtered.append(it)
        return {"items": filtered, "total": len(filtered)}
    finally:
        conn.close()


def _get_alerts(u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        items = _load_enriched_items(conn, u["role"])
        exp_expired = [i for i in items if i["quantity_available"] > 0 and i["expiry_status"] == "expired"]
        exp_14 = [i for i in items if i["quantity_available"] > 0 and i["expiry_status"] == "urgent_14"]
        exp_30 = [i for i in items if i["quantity_available"] > 0 and i["expiry_status"] == "warning_30"]
        needs_wash = [i for i in items if i["quantity_available"] > 0 and i["category"] == "clothes" and i["wash_status"] == "Needs Washing"]
        seen = set()
        low_stock = []
        for i in items:
            if i["is_low_stock"]:
                key = (i["category"], i["name"].lower())
                if key not in seen:
                    seen.add(key)
                    low_stock.append(
                        {
                            "category": i["category"],
                            "name": i["name"],
                            "unit": i["unit"],
                            "aggregate_available": i["aggregate_available"],
                            "effective_threshold": i["effective_threshold"],
                        }
                    )
        return {
            "expired": exp_expired,
            "expiring_14": exp_14,
            "expiring_30": exp_30,
            "low_stock": low_stock,
            "needs_washing": needs_wash,
        }
    finally:
        conn.close()


def _update_item_condition(item_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        with transaction(conn):
            row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise APIError(404, "Inventory item not found.")

            new_condition = clean_str(payload.get("condition", row["condition"]), "Condition", required=True).lower()
            if new_condition not in CONDITIONS:
                raise ValidationError(f"Invalid condition '{new_condition}'.")
            if new_condition in {"damaged", "expired"}:
                raise ValidationError(
                    "To mark stock as damaged or expired (deducting available units), use the Write-Off action so it is recorded in the audit log."
                )
            new_wash = row["wash_status"]
            if row["category"] == "clothes" and "wash_status" in payload:
                new_wash = clean_str(payload.get("wash_status"), "Wash status", required=True)
                if new_wash not in WASH_STATUSES:
                    raise ValidationError("Wash status must be 'Washed & Ready' or 'Needs Washing'.")
                if new_wash == "Needs Washing" and new_condition in {"new", "good"}:
                    new_condition = "needs_washing"
                elif new_wash == "Washed & Ready" and new_condition == "needs_washing":
                    new_condition = "good"
            if payload.get("ready_for_dispatch") and row["category"] == "clothes" and new_wash != "Washed & Ready":
                raise ValidationError("Unwashed clothing cannot be marked ready for dispatch.")

            new_loc = clean_str(payload.get("storage_location", row["storage_location"]), "Storage location", required=True, max_len=120)
            new_notes = clean_str(payload.get("notes", row["notes"]), "Notes", required=False, max_len=400)
            new_threshold = (
                parse_positive_float(payload.get("min_threshold"), "Low-stock threshold", allow_zero=True)
                if ("min_threshold" in payload and u["role"] == "admin")
                else row["min_threshold"]
            )
            now = utc_now_iso()
            conn.execute(
                """
                UPDATE inventory_items
                SET condition = ?, wash_status = ?, storage_location = ?, notes = ?, min_threshold = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_condition, new_wash, new_loc, new_notes, new_threshold, now, item_id),
            )
        items = _load_enriched_items(conn, u["role"])
        return next(i for i in items if i["id"] == item_id)
    finally:
        conn.close()


def _writeoff_item(item_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    tx_type = clean_str(payload.get("tx_type"), "Write-off type", required=True).upper()
    if tx_type not in {"DAMAGED", "EXPIRED"}:
        raise ValidationError("Write-off type must be DAMAGED or EXPIRED.")
    qty = parse_positive_float(payload.get("quantity"), "Quantity", allow_zero=False)
    reason = clean_str(payload.get("reason"), "Reason", required=True, max_len=300)
    now = utc_now_iso()

    conn = get_connection()
    try:
        with transaction(conn):
            row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise APIError(404, "Inventory item not found.")
            avail = float(row["quantity_available"])
            if qty > avail:
                raise ValidationError(
                    f"Cannot write off {qty:g} {row['unit']}; only {avail:g} {row['unit']} available."
                )
            new_avail = round(avail - qty, 2)
            new_cond = row["condition"]
            if new_avail == 0:
                new_cond = "damaged" if tx_type == "DAMAGED" else "expired"
            conn.execute(
                "UPDATE inventory_items SET quantity_available = ?, condition = ?, updated_at = ? WHERE id = ?",
                (new_avail, new_cond, now, item_id),
            )
            conn.execute(
                """
                INSERT INTO transactions (
                    tx_type, inventory_item_id, batch_code, item_name, category,
                    quantity_change, quantity_after, unit, reference_type, reference_id,
                    reference_code, actor_user_id, actor_name, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'writeoff', ?, ?, ?, ?, ?, ?)
                """,
                (
                    tx_type, item_id, row["batch_code"], row["name"], row["category"],
                    -qty, new_avail, row["unit"], item_id, row["batch_code"],
                    u["id"], u["full_name"], reason, now,
                ),
            )
        items = _load_enriched_items(conn, u["role"])
        return next(i for i in items if i["id"] == item_id)
    finally:
        conn.close()


def _list_thresholds() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT t.*, u.full_name AS updated_by_name
            FROM stock_thresholds t
            LEFT JOIN users u ON u.id = t.updated_by_user_id
            ORDER BY t.category, t.item_name
            """
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def _upsert_threshold(payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    category = clean_str(payload.get("category"), "Category", required=True).lower()
    if category not in CATEGORIES:
        raise ValidationError("Category must be groceries, clothes, or books.")
    item_name = clean_str(payload.get("item_name"), "Item name", required=True, max_len=150)
    unit = clean_str(payload.get("unit"), "Unit", required=False, max_len=30) or "kg"
    min_qty = parse_positive_float(payload.get("min_quantity"), "Minimum threshold", allow_zero=False)
    now = utc_now_iso()

    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO stock_thresholds (category, item_name, unit, min_quantity, updated_by_user_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(category, item_name) DO UPDATE SET
                unit = excluded.unit,
                min_quantity = excluded.min_quantity,
                updated_by_user_id = excluded.updated_by_user_id,
                updated_at = excluded.updated_at
            """,
            (category, item_name, unit, min_qty, u["id"], now),
        )
        row = conn.execute(
            "SELECT * FROM stock_thresholds WHERE category = ? AND lower(item_name) = lower(?)",
            (category, item_name),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _delete_threshold(th_id: int) -> dict[str, Any]:
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM stock_thresholds WHERE id = ?", (th_id,))
        if cur.rowcount == 0:
            raise APIError(404, "Threshold rule not found.")
        return {"ok": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Shelters & Wishlists
# ---------------------------------------------------------------------------

def _list_shelters(u: dict[str, Any]) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        if u["role"] == "shelter" and u.get("shelter_id"):
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM wishlists w WHERE w.shelter_id = s.id AND w.status = 'open') AS open_wishlists,
                       (SELECT COUNT(*) FROM dispatches d WHERE d.shelter_id = s.id) AS total_dispatches
                FROM shelters s
                WHERE s.id = ?
                """,
                (u["shelter_id"],),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM wishlists w WHERE w.shelter_id = s.id AND w.status = 'open') AS open_wishlists,
                       (SELECT COUNT(*) FROM dispatches d WHERE d.shelter_id = s.id) AS total_dispatches
                FROM shelters s
                ORDER BY s.active DESC, s.name ASC
                """
            ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def _create_shelter(payload: dict[str, Any]) -> dict[str, Any]:
    name = clean_str(payload.get("name"), "Shelter name", required=True, max_len=140)
    shelter_type = clean_str(payload.get("shelter_type"), "Shelter type", required=False, max_len=60) or "Old-Age Home"
    address = clean_str(payload.get("address"), "Address", required=True, max_len=240)
    contact_person = clean_str(payload.get("contact_person"), "Contact person", required=True, max_len=120)
    phone = validate_phone(payload.get("phone"), required=False)
    email = validate_email(payload.get("email"), required=False)
    resident_count = int(parse_positive_float(payload.get("resident_count", 0), "Resident count", allow_zero=True))
    preferred_languages = clean_str(payload.get("preferred_languages"), "Preferred languages", required=False, max_len=160) or "English"
    dietary_notes = clean_str(payload.get("dietary_notes"), "Dietary notes", required=False, max_len=300)
    now = utc_now_iso()

    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO shelters (
                name, shelter_type, address, contact_person, phone, email,
                resident_count, preferred_languages, dietary_notes, active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (name, shelter_type, address, contact_person, phone, email, resident_count, preferred_languages, dietary_notes, now),
        )
        sid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return dict(conn.execute("SELECT * FROM shelters WHERE id = ?", (sid,)).fetchone())
    finally:
        conn.close()


def _update_shelter(shelter_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM shelters WHERE id = ?", (shelter_id,)).fetchone()
        if not row:
            raise APIError(404, "Shelter not found.")
        name = clean_str(payload.get("name", row["name"]), "Shelter name", required=True, max_len=140)
        shelter_type = clean_str(payload.get("shelter_type", row["shelter_type"]), "Shelter type", required=False, max_len=60)
        address = clean_str(payload.get("address", row["address"]), "Address", required=True, max_len=240)
        contact_person = clean_str(payload.get("contact_person", row["contact_person"]), "Contact person", required=True, max_len=120)
        phone = validate_phone(payload.get("phone", row["phone"]), required=False)
        email = validate_email(payload.get("email", row["email"]), required=False)
        resident_count = int(parse_positive_float(payload.get("resident_count", row["resident_count"]), "Resident count", allow_zero=True))
        preferred_languages = clean_str(payload.get("preferred_languages", row["preferred_languages"]), "Preferred languages", required=False, max_len=160)
        dietary_notes = clean_str(payload.get("dietary_notes", row["dietary_notes"]), "Dietary notes", required=False, max_len=300)
        active = int(bool(payload["active"])) if "active" in payload else row["active"]

        conn.execute(
            """
            UPDATE shelters SET name=?, shelter_type=?, address=?, contact_person=?, phone=?, email=?,
            resident_count=?, preferred_languages=?, dietary_notes=?, active=? WHERE id=?
            """,
            (name, shelter_type, address, contact_person, phone, email, resident_count, preferred_languages, dietary_notes, active, shelter_id),
        )
        return dict(conn.execute("SELECT * FROM shelters WHERE id = ?", (shelter_id,)).fetchone())
    finally:
        conn.close()


def _list_wishlists(u: dict[str, Any], shelter_id_str: str, status: str) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        clauses = []
        params: list[Any] = []
        if u["role"] == "shelter":
            clauses.append("w.shelter_id = ?")
            params.append(u["shelter_id"])
        elif shelter_id_str:
            clauses.append("w.shelter_id = ?")
            params.append(_parse_id(shelter_id_str))
        if status:
            clauses.append("w.status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT w.*, s.name AS shelter_name, usr.full_name AS submitted_by_name
            FROM wishlists w
            JOIN shelters s ON s.id = w.shelter_id
            LEFT JOIN users usr ON usr.id = w.submitted_by_user_id
            {where}
            ORDER BY CASE w.priority WHEN 'urgent' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3 ELSE 4 END,
                     w.target_month DESC, w.id DESC
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def _create_wishlist(payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    if u["role"] == "shelter":
        shelter_id = u.get("shelter_id")
        if not shelter_id:
            raise APIError(403, "Your account is not linked to a shelter.")
    else:
        if not payload.get("shelter_id"):
            raise ValidationError("Please select a shelter.")
        shelter_id = int(payload["shelter_id"])

    category = clean_str(payload.get("category"), "Category", required=True).lower()
    if category not in CATEGORIES:
        raise ValidationError("Category must be groceries, clothes, or books.")
    desc = clean_str(payload.get("item_description"), "Item description", required=True, max_len=200)
    qty = parse_positive_float(payload.get("quantity_needed"), "Quantity needed", allow_zero=False)
    unit = clean_str(payload.get("unit"), "Unit", required=False, max_len=30) or "units"
    priority = clean_str(payload.get("priority", "medium"), "Priority", required=False).lower()
    if priority not in WISHLIST_PRIORITIES:
        raise ValidationError("Priority must be low, medium, high, or urgent.")
    target_month = clean_str(payload.get("target_month") or date.today().strftime("%Y-%m"), "Target month", required=True, max_len=7)
    if len(target_month) != 7 or target_month[4] != "-":
        raise ValidationError("Target month must be in YYYY-MM format.")
    notes = clean_str(payload.get("notes"), "Notes", required=False, max_len=300)
    now = utc_now_iso()

    conn = get_connection()
    try:
        exists = conn.execute("SELECT 1 FROM shelters WHERE id = ?", (shelter_id,)).fetchone()
        if not exists:
            raise ValidationError("Selected shelter does not exist.")
        conn.execute(
            """
            INSERT INTO wishlists (
                shelter_id, category, item_description, quantity_needed, unit, priority,
                target_month, notes, status, submitted_by_user_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
            """,
            (shelter_id, category, desc, qty, unit, priority, target_month, notes, u["id"], now, now),
        )
        wid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        row = conn.execute(
            "SELECT w.*, s.name AS shelter_name FROM wishlists w JOIN shelters s ON s.id = w.shelter_id WHERE w.id = ?",
            (wid,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _update_wishlist(wl_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM wishlists WHERE id = ?", (wl_id,)).fetchone()
        if not row:
            raise APIError(404, "Wishlist item not found.")
        if u["role"] == "shelter" and row["shelter_id"] != u.get("shelter_id"):
            raise APIError(403, "You can only update your own shelter's wishlist.")
        new_status = clean_str(payload.get("status", row["status"]), "Status", required=True).lower()
        if new_status not in {"open", "partially_fulfilled", "fulfilled", "cancelled"}:
            raise ValidationError("Invalid wishlist status.")
        conn.execute(
            "UPDATE wishlists SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, utc_now_iso(), wl_id),
        )
        updated = conn.execute(
            "SELECT w.*, s.name AS shelter_name FROM wishlists w JOIN shelters s ON s.id = w.shelter_id WHERE w.id = ?",
            (wl_id,),
        ).fetchone()
        return dict(updated)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Outbound Dispatches, Packing Deduction, Handover, Receipt Confirmation
# ---------------------------------------------------------------------------

def _get_dispatch_detail(dsp_id: int, u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT d.*,
                   s.name AS shelter_name, s.shelter_type, s.address AS shelter_address,
                   s.contact_person AS shelter_contact, s.phone AS shelter_phone,
                   req.full_name AS requested_by_name,
                   app.full_name AS approved_by_name,
                   pck.full_name AS packed_by_name,
                   cnf.full_name AS confirmed_by_name
            FROM dispatches d
            JOIN shelters s ON s.id = d.shelter_id
            LEFT JOIN users req ON req.id = d.requested_by_user_id
            LEFT JOIN users app ON app.id = d.approved_by_user_id
            LEFT JOIN users pck ON pck.id = d.packed_by_user_id
            LEFT JOIN users cnf ON cnf.id = d.confirmed_by_user_id
            WHERE d.id = ?
            """,
            (dsp_id,),
        ).fetchone()
        if not row:
            raise APIError(404, "Dispatch record not found.")
        if u["role"] == "shelter" and row["shelter_id"] != u.get("shelter_id"):
            raise APIError(403, "You can only view dispatches assigned to your shelter.")
        items = _rows_to_dicts(
            conn.execute(
                """
                SELECT di.id, di.inventory_item_id, di.quantity,
                       i.batch_code, i.name, i.category, i.unit, i.storage_location,
                       i.expiry_date, i.wash_status, i.clothing_size, i.clothing_gender,
                       i.book_language, i.large_print, i.quantity_available
                FROM dispatch_items di
                JOIN inventory_items i ON i.id = di.inventory_item_id
                WHERE di.dispatch_id = ?
                ORDER BY i.category, i.name
                """,
                (dsp_id,),
            ).fetchall()
        )
        data = dict(row)
        data["items"] = items
        return data
    finally:
        conn.close()


def _list_dispatches(u: dict[str, Any], status: str) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        clauses = []
        params: list[Any] = []
        if u["role"] == "shelter":
            clauses.append("d.shelter_id = ?")
            params.append(u["shelter_id"])
        if status:
            clauses.append("d.status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT d.*, s.name AS shelter_name, s.shelter_type,
                   COUNT(di.id) AS item_lines,
                   COALESCE(SUM(di.quantity), 0) AS total_units,
                   req.full_name AS requested_by_name,
                   app.full_name AS approved_by_name
            FROM dispatches d
            JOIN shelters s ON s.id = d.shelter_id
            LEFT JOIN dispatch_items di ON di.dispatch_id = d.id
            LEFT JOIN users req ON req.id = d.requested_by_user_id
            LEFT JOIN users app ON app.id = d.approved_by_user_id
            {where}
            GROUP BY d.id
            ORDER BY d.id DESC
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def _create_dispatch(payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    if not payload.get("shelter_id"):
        raise ValidationError("Please select a destination shelter.")
    shelter_id = int(payload["shelter_id"])
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError("Select at least one inventory item to allocate.")
    notes = clean_str(payload.get("notes"), "Notes", required=False, max_len=400)
    auto_approve = bool(payload.get("auto_approve")) and u["role"] == "admin"
    now = utc_now_iso()
    today = date.today()

    conn = get_connection()
    try:
        with transaction(conn):
            shelter = conn.execute("SELECT id, name FROM shelters WHERE id = ? AND active = 1", (shelter_id,)).fetchone()
            if not shelter:
                raise ValidationError("Selected shelter is not active or does not exist.")

            seen_ids: set[int] = set()
            validated_lines: list[tuple[int, float]] = []
            for line in raw_items:
                item_id = int(line.get("inventory_item_id") or 0)
                qty = parse_positive_float(line.get("quantity"), "Dispatch quantity", allow_zero=False)
                if item_id in seen_ids:
                    raise ValidationError("Duplicate item in the same dispatch allocation.")
                seen_ids.add(item_id)
                row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
                if not row:
                    raise ValidationError(f"Inventory item #{item_id} not found.")
                eligible, reason = is_item_dispatch_eligible(dict(row), today)
                if not eligible:
                    raise ValidationError(f"{row['name']} ({row['batch_code']}): {reason}")
                if qty > float(row["quantity_available"]):
                    raise ValidationError(
                        f"Insufficient stock for {row['name']} ({row['batch_code']}): "
                        f"requested {qty:g} {row['unit']}, available {row['quantity_available']:g} {row['unit']}."
                    )
                validated_lines.append((item_id, qty))

            manifest_number = _next_sequence_code(conn, "dispatches", "manifest_number", "DSP")
            status = "approved" if auto_approve else "pending_approval"
            conn.execute(
                """
                INSERT INTO dispatches (
                    manifest_number, shelter_id, status, stock_deducted,
                    requested_by_user_id, approved_by_user_id, approved_at,
                    notes, created_at, updated_at
                ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest_number, shelter_id, status, u["id"],
                    u["id"] if auto_approve else None,
                    now if auto_approve else None,
                    notes, now, now,
                ),
            )
            dsp_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.executemany(
                "INSERT INTO dispatch_items (dispatch_id, inventory_item_id, quantity) VALUES (?, ?, ?)",
                [(dsp_id, iid, q) for iid, q in validated_lines],
            )
        # Note: stock is intentionally NOT deducted until marked packed or delivered!
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _deduct_dispatch_stock(conn: sqlite3.Connection, dsp: sqlite3.Row, u: dict[str, Any], now: str) -> None:
    """Atomically validate eligibility & deduct inventory stock once per dispatch."""
    if dsp["stock_deducted"]:
        return
    today = date.today()
    shelter_name = conn.execute("SELECT name FROM shelters WHERE id = ?", (dsp["shelter_id"],)).fetchone()[0]
    lines = conn.execute(
        """
        SELECT di.quantity, i.*
        FROM dispatch_items di
        JOIN inventory_items i ON i.id = di.inventory_item_id
        WHERE di.dispatch_id = ?
        """,
        (dsp["id"],),
    ).fetchall()
    if not lines:
        raise ValidationError("Dispatch has no items to pack.")

    for line in lines:
        eligible, reason = is_item_dispatch_eligible(dict(line), today)
        if not eligible:
            raise ValidationError(f"Cannot pack {line['name']} ({line['batch_code']}): {reason}")
        qty = float(line["quantity"])
        avail = float(line["quantity_available"])
        if qty > avail:
            raise ValidationError(
                f"Negative stock blocked for {line['name']} ({line['batch_code']}): "
                f"need {qty:g}, only {avail:g} {line['unit']} available."
            )
        new_avail = round(avail - qty, 2)
        conn.execute(
            "UPDATE inventory_items SET quantity_available = ?, updated_at = ? WHERE id = ?",
            (new_avail, now, line["id"]),
        )
        conn.execute(
            """
            INSERT INTO transactions (
                tx_type, inventory_item_id, batch_code, item_name, category,
                quantity_change, quantity_after, unit, reference_type, reference_id,
                reference_code, actor_user_id, actor_name, reason, created_at
            ) VALUES ('OUT', ?, ?, ?, ?, ?, ?, ?, 'dispatch', ?, ?, ?, ?, ?, ?)
            """,
            (
                line["id"], line["batch_code"], line["name"], line["category"],
                -qty, new_avail, line["unit"], dsp["id"], dsp["manifest_number"],
                u["id"], u["full_name"], f"Packed for dispatch to {shelter_name}", now,
            ),
        )
    conn.execute(
        "UPDATE dispatches SET stock_deducted = 1, packed_by_user_id = ?, packed_at = ? WHERE id = ?",
        (u["id"], now, dsp["id"]),
    )


def _transition_dispatch_approval(dsp_id: int, approve: bool, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        with transaction(conn):
            dsp = conn.execute("SELECT * FROM dispatches WHERE id = ?", (dsp_id,)).fetchone()
            if not dsp:
                raise APIError(404, "Dispatch not found.")
            if dsp["status"] != "pending_approval":
                raise ValidationError(f"Only pending dispatches can be approved or rejected (current: {dsp['status']}).")
            now = utc_now_iso()
            new_status = "approved" if approve else "rejected"
            note = clean_str(payload.get("notes"), "Decision notes", required=False, max_len=300)
            combined_notes = f"{dsp['notes']}\n[{new_status.upper()}] {note}".strip() if note else dsp["notes"]
            conn.execute(
                "UPDATE dispatches SET status = ?, approved_by_user_id = ?, approved_at = ?, notes = ?, updated_at = ? WHERE id = ?",
                (new_status, u["id"], now, combined_notes, now, dsp_id),
            )
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _cancel_dispatch(dsp_id: int, u: dict[str, Any]) -> dict[str, Any]:
    conn = get_connection()
    try:
        with transaction(conn):
            dsp = conn.execute("SELECT * FROM dispatches WHERE id = ?", (dsp_id,)).fetchone()
            if not dsp:
                raise APIError(404, "Dispatch not found.")
            if dsp["stock_deducted"] or dsp["status"] in {"packed", "delivered", "confirmed"}:
                raise ValidationError("Cannot cancel a dispatch after stock has already been packed or delivered.")
            if dsp["status"] in {"cancelled", "rejected"}:
                raise ValidationError("Dispatch is already closed.")
            conn.execute(
                "UPDATE dispatches SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (utc_now_iso(), dsp_id),
            )
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _pack_dispatch(dsp_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    volunteer_name = clean_str(payload.get("volunteer_name"), "Volunteer name", required=False, max_len=120) or u["full_name"]
    now = utc_now_iso()
    conn = get_connection()
    try:
        with transaction(conn):
            dsp = conn.execute("SELECT * FROM dispatches WHERE id = ?", (dsp_id,)).fetchone()
            if not dsp:
                raise APIError(404, "Dispatch not found.")
            if dsp["status"] != "approved":
                raise ValidationError("Dispatch must be approved by an Admin before it can be packed.")
            _deduct_dispatch_stock(conn, dsp, u, now)
            conn.execute(
                "UPDATE dispatches SET status = 'packed', volunteer_name = ?, updated_at = ? WHERE id = ?",
                (volunteer_name, now, dsp_id),
            )
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _deliver_dispatch(dsp_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    delivery_date = parse_iso_date(payload.get("delivery_date") or date.today().isoformat(), "Delivery date", required=True)
    volunteer_name = clean_str(payload.get("volunteer_name"), "Volunteer name", required=True, max_len=120)
    recipient_name = clean_str(payload.get("recipient_name"), "Recipient name", required=True, max_len=120)
    recipient_signature = clean_str(payload.get("recipient_signature"), "Recipient sign-off", required=False, max_len=200000) or recipient_name
    handover_notes = clean_str(payload.get("handover_notes"), "Handover notes", required=False, max_len=400)
    now = utc_now_iso()

    conn = get_connection()
    try:
        with transaction(conn):
            dsp = conn.execute("SELECT * FROM dispatches WHERE id = ?", (dsp_id,)).fetchone()
            if not dsp:
                raise APIError(404, "Dispatch not found.")
            if dsp["status"] not in {"approved", "packed"}:
                raise ValidationError("Only approved or packed dispatches can be marked as delivered.")
            # Deduct stock if transitioning directly from approved -> delivered
            if not dsp["stock_deducted"]:
                _deduct_dispatch_stock(conn, dsp, u, now)
            conn.execute(
                """
                UPDATE dispatches
                SET status = 'delivered', delivery_date = ?, volunteer_name = ?,
                    recipient_name = ?, recipient_signature = ?, handover_notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (delivery_date, volunteer_name, recipient_name, recipient_signature, handover_notes, now, dsp_id),
            )
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _confirm_dispatch(dsp_id: int, payload: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    notes = clean_str(payload.get("confirmation_notes"), "Confirmation notes", required=False, max_len=400)
    recipient_name = clean_str(payload.get("recipient_name"), "Recipient name", required=False, max_len=120)
    now = utc_now_iso()
    conn = get_connection()
    try:
        with transaction(conn):
            dsp = conn.execute("SELECT * FROM dispatches WHERE id = ?", (dsp_id,)).fetchone()
            if not dsp:
                raise APIError(404, "Dispatch not found.")
            if u["role"] == "shelter" and dsp["shelter_id"] != u.get("shelter_id"):
                raise APIError(403, "You can only confirm deliveries addressed to your shelter.")
            if dsp["status"] != "delivered":
                raise ValidationError("Only delivered packages can be confirmed as received.")
            conn.execute(
                """
                UPDATE dispatches
                SET status = 'confirmed',
                    recipient_name = COALESCE(NULLIF(?, ''), recipient_name),
                    confirmed_by_user_id = ?,
                    confirmed_at = ?,
                    confirmation_notes = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (recipient_name, u["id"], now, notes, now, dsp_id),
            )
        return _get_dispatch_detail(dsp_id, u)
    finally:
        conn.close()


def _build_manifest_pdf(dsp_id: int, u: dict[str, Any]) -> tuple[bytes, str]:
    d = _get_dispatch_detail(dsp_id, u)
    pdf = SimplePDF(
        title="Packing Slip & Delivery Manifest",
        subtitle=f"Manifest: {d['manifest_number']}  |  Status: {d['status'].replace('_', ' ').title()}",
        footer_note="Donation Inventory Tracker - Official Outbound Dispatch Manifest",
    )
    pdf.add_kv_grid(
        [
            ("Destination Shelter", f"{d['shelter_name']} ({d['shelter_type']})"),
            ("Address", d["shelter_address"]),
            ("Contact Person", f"{d['shelter_contact']} ({d.get('shelter_phone') or '-'})"),
            ("Delivery Date", d.get("delivery_date") or "Pending"),
            ("Volunteer / Staff", d.get("volunteer_name") or d.get("requested_by_name") or "-"),
            ("Approved By", d.get("approved_by_name") or "Pending Admin Approval"),
            ("Stock Deducted", "Yes (Packed/Delivered)" if d["stock_deducted"] else "No (Reserved only)"),
            ("Recipient Sign-Off", d.get("recipient_name") or "Pending"),
        ],
        cols=2,
    )
    pdf.add_section_title("Allocated Items")
    rows = []
    for it in d["items"]:
        extra = ""
        if it["category"] == "groceries" and it.get("expiry_date"):
            extra = f"Exp: {it['expiry_date']}"
        elif it["category"] == "clothes":
            extra = f"{it.get('clothing_size','')} {it.get('clothing_gender','')} ({it.get('wash_status','')})"
        elif it["category"] == "books":
            extra = f"{it.get('book_language','')}{' Large-Print' if it.get('large_print') else ''}"
        rows.append(
            [it["batch_code"], it["name"], it["category"].capitalize(), f"{it['quantity']:g} {it['unit']}", it["storage_location"], extra]
        )
    pdf.add_table(
        ["Batch Code", "Item", "Category", "Quantity", "Pick Location", "Details"],
        rows,
        [1.4, 2.0, 0.9, 0.9, 1.7, 1.6],
    )
    if d.get("handover_notes"):
        pdf.add_section_title("Handover Notes")
        pdf.add_paragraph(d["handover_notes"])
    if d.get("confirmation_notes"):
        pdf.add_section_title("Shelter Receipt Confirmation")
        pdf.add_paragraph(f"Confirmed by {d.get('confirmed_by_name') or 'Shelter Representative'}: {d['confirmation_notes']}")
    pdf.add_signature_block(["Packed & Dispatched By (Volunteer)", "Received By (Shelter Representative)"])
    return pdf.render(), f"{d['manifest_number']}.pdf"


# ---------------------------------------------------------------------------
# Audit Transactions Log (Read-only, Admin only)
# ---------------------------------------------------------------------------

def _list_transactions(tx_type: str, q: str) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        clauses = []
        params: list[Any] = []
        if tx_type and tx_type.upper() in {"IN", "OUT", "DAMAGED", "EXPIRED"}:
            clauses.append("tx_type = ?")
            params.append(tx_type.upper())
        if q:
            like = f"%{q}%"
            clauses.append("(batch_code LIKE ? OR item_name LIKE ? OR reference_code LIKE ? OR actor_name LIKE ? OR reason LIKE ?)")
            params.extend([like, like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM transactions {where} ORDER BY id DESC LIMIT 300",
            params,
        ).fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Impact Reports & CSV / PDF Exports
# ---------------------------------------------------------------------------

def _build_impact_report(date_from: str, date_to: str) -> dict[str, Any]:
    conn = get_connection()
    try:
        d_from = parse_iso_date(date_from, "From date") if date_from else None
        d_to = parse_iso_date(date_to, "To date") if date_to else None

        in_clauses = ["1=1"]
        in_params: list[Any] = []
        if d_from:
            in_clauses.append("d.donation_date >= ?")
            in_params.append(d_from)
        if d_to:
            in_clauses.append("d.donation_date <= ?")
            in_params.append(d_to)
        in_where = " AND ".join(in_clauses)

        out_clauses = ["dp.stock_deducted = 1"]
        out_params: list[Any] = []
        if d_from:
            out_clauses.append("COALESCE(dp.delivery_date, substr(dp.packed_at,1,10)) >= ?")
            out_params.append(d_from)
        if d_to:
            out_clauses.append("COALESCE(dp.delivery_date, substr(dp.packed_at,1,10)) <= ?")
            out_params.append(d_to)
        out_where = " AND ".join(out_clauses)

        tx_clauses = ["tx_type IN ('DAMAGED','EXPIRED')"]
        tx_params: list[Any] = []
        if d_from:
            tx_clauses.append("substr(created_at,1,10) >= ?")
            tx_params.append(d_from)
        if d_to:
            tx_clauses.append("substr(created_at,1,10) <= ?")
            tx_params.append(d_to)
        tx_where = " AND ".join(tx_clauses)

        total_collected = conn.execute(
            f"SELECT COALESCE(SUM(i.quantity_received), 0) FROM inventory_items i JOIN donations d ON d.id = i.donation_id WHERE {in_where}",
            in_params,
        ).fetchone()[0]
        total_distributed = conn.execute(
            f"SELECT COALESCE(SUM(di.quantity), 0) FROM dispatch_items di JOIN dispatches dp ON dp.id = di.dispatch_id WHERE {out_where}",
            out_params,
        ).fetchone()[0]
        total_writeoff = conn.execute(
            f"SELECT COALESCE(SUM(ABS(quantity_change)), 0) FROM transactions WHERE {tx_where}",
            tx_params,
        ).fetchone()[0]

        by_category = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT i.category,
                       COUNT(i.id) AS batch_count,
                       ROUND(COALESCE(SUM(i.quantity_received), 0), 2) AS collected_units,
                       ROUND(COALESCE(SUM(i.quantity_available), 0), 2) AS on_hand_units
                FROM inventory_items i
                JOIN donations d ON d.id = i.donation_id
                WHERE {in_where}
                GROUP BY i.category
                ORDER BY i.category
                """,
                in_params,
            ).fetchall()
        )

        by_drive = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT d.collection_drive,
                       COUNT(DISTINCT d.id) AS donation_count,
                       COUNT(i.id) AS item_lines,
                       ROUND(COALESCE(SUM(i.quantity_received), 0), 2) AS total_units
                FROM donations d
                LEFT JOIN inventory_items i ON i.donation_id = d.id
                WHERE {in_where}
                GROUP BY d.collection_drive
                ORDER BY total_units DESC
                """,
                in_params,
            ).fetchall()
        )

        by_shelter = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT s.name AS shelter_name,
                       s.shelter_type,
                       COUNT(DISTINCT dp.id) AS dispatch_count,
                       ROUND(COALESCE(SUM(di.quantity), 0), 2) AS total_units_delivered
                FROM shelters s
                LEFT JOIN dispatches dp ON dp.shelter_id = s.id AND ({out_where})
                LEFT JOIN dispatch_items di ON di.dispatch_id = dp.id
                GROUP BY s.id
                ORDER BY total_units_delivered DESC, s.name ASC
                """,
                out_params,
            ).fetchall()
        )

        return {
            "date_from": d_from,
            "date_to": d_to,
            "totals": {
                "collected": round(float(total_collected), 2),
                "distributed": round(float(total_distributed), 2),
                "damaged_or_expired": round(float(total_writeoff), 2),
            },
            "by_category": by_category,
            "by_drive": by_drive,
            "by_shelter": by_shelter,
        }
    finally:
        conn.close()


def _build_impact_csv(date_from: str, date_to: str) -> tuple[bytes, str]:
    report = _build_impact_report(date_from, date_to)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Donation Inventory Tracker - Impact Report"])
    writer.writerow(["Period", f"{report['date_from'] or 'All time'} to {report['date_to'] or 'Today'}"])
    writer.writerow([])
    writer.writerow(["Summary Metric", "Total Units"])
    writer.writerow(["Total Collected", report["totals"]["collected"]])
    writer.writerow(["Total Distributed", report["totals"]["distributed"]])
    writer.writerow(["Damaged / Expired", report["totals"]["damaged_or_expired"]])
    writer.writerow([])
    writer.writerow(["Distribution by Shelter", "Shelter Type", "Dispatches", "Units Delivered"])
    for r in report["by_shelter"]:
        writer.writerow([r["shelter_name"], r["shelter_type"], r["dispatch_count"], r["total_units_delivered"]])
    writer.writerow([])
    writer.writerow(["Collections by Drive", "Donations", "Item Lines", "Units Collected"])
    for r in report["by_drive"]:
        writer.writerow([r["collection_drive"], r["donation_count"], r["item_lines"], r["total_units"]])
    writer.writerow([])
    writer.writerow(["Inventory by Category", "Batches", "Collected Units", "Currently On Hand"])
    for r in report["by_category"]:
        writer.writerow([r["category"].capitalize(), r["batch_count"], r["collected_units"], r["on_hand_units"]])
    stamp = date.today().isoformat()
    return buf.getvalue().encode("utf-8"), f"impact-report-{stamp}.csv"


def _build_impact_pdf(date_from: str, date_to: str) -> tuple[bytes, str]:
    report = _build_impact_report(date_from, date_to)
    period = f"{report['date_from'] or 'All time'} to {report['date_to'] or date.today().isoformat()}"
    pdf = SimplePDF(
        title="Community Impact Report",
        subtitle=f"Donation Inventory Tracker  |  Period: {period}",
        footer_note=f"Generated on {date.today().isoformat()} - Read-only verified summary",
    )
    pdf.add_kv_grid(
        [
            ("Total Units Collected", f"{report['totals']['collected']:g}"),
            ("Total Units Distributed", f"{report['totals']['distributed']:g}"),
            ("Damaged / Expired Write-Offs", f"{report['totals']['damaged_or_expired']:g}"),
            ("Partner Shelters Served", str(sum(1 for r in report["by_shelter"] if r["dispatch_count"] > 0))),
        ],
        cols=2,
    )
    pdf.add_section_title("Distribution by Shelter / Old-Age Home")
    pdf.add_table(
        ["Shelter Name", "Type", "Dispatches", "Units Delivered"],
        [[r["shelter_name"], r["shelter_type"], str(r["dispatch_count"]), f"{r['total_units_delivered']:g}"] for r in report["by_shelter"]],
        [2.8, 1.4, 1.0, 1.2],
    )
    pdf.add_section_title("Collections by Drive")
    pdf.add_table(
        ["Collection Drive", "Donations", "Item Lines", "Units Collected"],
        [[r["collection_drive"], str(r["donation_count"]), str(r["item_lines"]), f"{r['total_units']:g}"] for r in report["by_drive"]],
        [2.8, 1.1, 1.1, 1.4],
    )
    pdf.add_section_title("Breakdown by Category")
    pdf.add_table(
        ["Category", "Batches", "Collected Units", "Currently On Hand"],
        [[r["category"].capitalize(), str(r["batch_count"]), f"{r['collected_units']:g}", f"{r['on_hand_units']:g}"] for r in report["by_category"]],
        [2.2, 1.2, 1.5, 1.5],
    )
    stamp = date.today().isoformat()
    return pdf.render(), f"impact-report-{stamp}.pdf"
