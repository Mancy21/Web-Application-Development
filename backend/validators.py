"""Server-side validation rules for donations, inventory, shelters, and dispatches."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

CATEGORIES = {"groceries", "clothes", "books"}
GROCERY_UNITS = {"kg", "liters", "packs", "cans", "units", "boxes", "bottles"}
CLOTHING_SIZES = {"XS", "S", "M", "L", "XL", "XXL", "Kids", "Free Size"}
CLOTHING_GENDERS = {"Men", "Women", "Unisex", "Kids"}
WASH_STATUSES = {"Washed & Ready", "Needs Washing"}
CONDITIONS = {"new", "good", "fair", "needs_washing", "damaged", "expired"}
WISHLIST_PRIORITIES = {"low", "medium", "high", "urgent"}
DISPATCH_STATUSES = {
    "pending_approval",
    "approved",
    "packed",
    "delivered",
    "confirmed",
    "rejected",
    "cancelled",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[+()\-\s\d]{7,20}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BATCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_]{2,39}$")


class ValidationError(ValueError):
    """Raised when incoming payload fails domain validation."""


def parse_iso_date(value: Any, field_name: str, required: bool = False) -> str | None:
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError(f"{field_name} is required.")
        return None
    text = str(value).strip()
    if not _DATE_RE.match(text):
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a valid calendar date.") from exc
    return text


def parse_positive_float(value: Any, field_name: str, allow_zero: bool = False) -> float:
    if value is None or str(value).strip() == "":
        raise ValidationError(f"{field_name} is required.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a valid number.") from exc
    if num < 0 or (num == 0 and not allow_zero):
        comparator = "zero or greater" if allow_zero else "greater than zero"
        raise ValidationError(f"{field_name} must be {comparator}.")
    return round(num, 2)


def clean_str(value: Any, field_name: str, required: bool = False, max_len: int = 200) -> str:
    text = str(value if value is not None else "").strip()
    if required and not text:
        raise ValidationError(f"{field_name} is required.")
    if len(text) > max_len:
        raise ValidationError(f"{field_name} must be at most {max_len} characters.")
    return text


def validate_email(value: Any, required: bool = False) -> str:
    email = clean_str(value, "Email", required=required, max_len=160)
    if email and not _EMAIL_RE.match(email):
        raise ValidationError("Please provide a valid email address.")
    return email


def validate_phone(value: Any, required: bool = False) -> str:
    phone = clean_str(value, "Phone number", required=required, max_len=30)
    if phone and not _PHONE_RE.match(phone):
        raise ValidationError("Please provide a valid phone number (7-20 digits/symbols).")
    return phone


def validate_batch_code(value: Any) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    code = str(value).strip().upper()
    if not _BATCH_RE.match(code):
        raise ValidationError(
            "Batch code must be 3-40 characters using letters, numbers, hyphens, or underscores."
        )
    return code


def validate_donor_payload(payload: dict) -> dict:
    is_anonymous = bool(payload.get("is_anonymous"))
    if is_anonymous:
        name = clean_str(payload.get("name"), "Donor name", required=False, max_len=120) or "Anonymous Walk-In"
        phone = ""
        email = ""
    else:
        name = clean_str(payload.get("name"), "Donor name", required=True, max_len=120)
        phone = validate_phone(payload.get("phone"), required=False)
        email = validate_email(payload.get("email"), required=False)
        if not phone and not email:
            raise ValidationError("Provide at least a phone number or email, or mark the donor as Anonymous Walk-In.")
    return {
        "name": name,
        "phone": phone,
        "email": email,
        "is_anonymous": 1 if is_anonymous else 0,
    }


def validate_item_payload(item: dict, today: date | None = None) -> dict:
    today = today or date.today()
    category = clean_str(item.get("category"), "Category", required=True).lower()
    if category not in CATEGORIES:
        raise ValidationError("Category must be one of: groceries, clothes, books.")

    name = clean_str(item.get("name"), "Item name", required=True, max_len=150)
    quantity = parse_positive_float(item.get("quantity"), "Quantity", allow_zero=False)
    unit = clean_str(item.get("unit"), "Unit", required=False, max_len=30) or (
        "kg" if category == "groceries" else "pieces"
    )
    storage_location = clean_str(item.get("storage_location"), "Storage location", required=True, max_len=120)
    batch_code = validate_batch_code(item.get("batch_code"))
    condition = clean_str(item.get("condition"), "Condition", required=False).lower() or "good"
    if condition not in CONDITIONS:
        raise ValidationError(f"Invalid condition '{condition}'.")

    notes = clean_str(item.get("notes"), "Notes", required=False, max_len=400)
    min_threshold = parse_positive_float(item.get("min_threshold", 0), "Low-stock threshold", allow_zero=True)

    # Category-specific fields & rules
    expiry_date = None
    is_staple = 0
    clothing_size = None
    clothing_gender = None
    wash_status = None
    senior_friendly = 0
    book_language = None
    book_genre = None
    large_print = 0

    if category == "groceries":
        unit_lower = unit.lower()
        if unit_lower not in GROCERY_UNITS:
            raise ValidationError(f"Grocery unit must be one of: {', '.join(sorted(GROCERY_UNITS))}.")
        unit = unit_lower
        expiry_date = parse_iso_date(item.get("expiry_date"), "Expiry date", required=True)
        exp_obj = datetime.strptime(expiry_date, "%Y-%m-%d").date()
        if exp_obj < today:
            raise ValidationError(
                f"Cannot log grocery '{name}' with a past expiry date ({expiry_date})."
            )
        if condition in {"expired"}:
            raise ValidationError("Fresh groceries cannot be logged as expired during intake.")
        is_staple = 1 if item.get("is_staple") else 0

    elif category == "clothes":
        clothing_size = clean_str(item.get("clothing_size"), "Clothing size", required=True, max_len=20)
        if clothing_size not in CLOTHING_SIZES:
            raise ValidationError(f"Clothing size must be one of: {', '.join(sorted(CLOTHING_SIZES))}.")
        clothing_gender = clean_str(item.get("clothing_gender"), "Clothing gender", required=True, max_len=20)
        if clothing_gender not in CLOTHING_GENDERS:
            raise ValidationError(f"Clothing gender must be one of: {', '.join(sorted(CLOTHING_GENDERS))}.")
        wash_status = clean_str(item.get("wash_status"), "Wash status", required=True, max_len=30)
        if wash_status not in WASH_STATUSES:
            raise ValidationError("Wash status must be 'Washed & Ready' or 'Needs Washing'.")
        # Keep condition aligned if unwashed
        if wash_status == "Needs Washing" and condition in {"new", "good"}:
            condition = "needs_washing"
        if item.get("ready_for_dispatch") and wash_status != "Washed & Ready":
            raise ValidationError("Unwashed clothing cannot be marked ready for dispatch.")
        senior_friendly = 1 if item.get("senior_friendly") else 0
        unit = "pieces"

    elif category == "books":
        book_language = clean_str(item.get("book_language"), "Book language", required=True, max_len=60)
        book_genre = clean_str(item.get("book_genre"), "Book genre", required=True, max_len=60)
        large_print = 1 if item.get("large_print") else 0
        senior_friendly = 1 if (item.get("senior_friendly") or large_print) else 0
        unit = "books"

    return {
        "category": category,
        "name": name,
        "quantity": quantity,
        "unit": unit,
        "storage_location": storage_location,
        "batch_code": batch_code,
        "condition": condition,
        "notes": notes,
        "min_threshold": min_threshold,
        "expiry_date": expiry_date,
        "is_staple": is_staple,
        "clothing_size": clothing_size,
        "clothing_gender": clothing_gender,
        "wash_status": wash_status,
        "senior_friendly": senior_friendly,
        "book_language": book_language,
        "book_genre": book_genre,
        "large_print": large_print,
    }


def is_item_dispatch_eligible(row: dict, today: date | None = None) -> tuple[bool, str | None]:
    """Check whether an inventory item is allowed to be allocated/dispatched."""
    today = today or date.today()
    if row["quantity_available"] <= 0:
        return False, "No available stock remaining."
    if row["condition"] == "damaged":
        return False, "Damaged items cannot be dispatched."
    if row["condition"] == "expired":
        return False, "Expired items cannot be dispatched."
    if row["category"] == "clothes" and row.get("wash_status") == "Needs Washing":
        return False, "Unwashed clothing must be washed before dispatch."
    if row["category"] == "groceries" and row.get("expiry_date"):
        exp_obj = datetime.strptime(row["expiry_date"], "%Y-%m-%d").date()
        if exp_obj < today:
            return False, f"Item expired on {row['expiry_date']} and cannot be dispatched."
    return True, None
