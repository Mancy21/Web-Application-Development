"""SQLite database initialization, schema constraints, immutable audit triggers, and seed data."""

from __future__ import annotations

import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from .config import DATABASE_PATH, SEED_DEMO_DATA
from .security import hash_password


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DATABASE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Atomic IMMEDIATE transaction helper to prevent race conditions on stock math."""
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        conn.execute("ROLLBACK;")
        raise


def generate_batch_code(category: str, conn: sqlite3.Connection | None = None) -> str:
    prefix_map = {"groceries": "GRC", "clothes": "CLT", "books": "BKS"}
    prefix = prefix_map.get(category, "INV")
    day_part = date.today().strftime("%Y%m%d")
    for _ in range(15):
        suffix = secrets.token_hex(2).upper()
        code = f"{prefix}-{day_part}-{suffix}"
        if conn is None:
            return code
        exists = conn.execute("SELECT 1 FROM inventory_items WHERE batch_code = ?", (code,)).fetchone()
        if not exists:
            return code
    return f"{prefix}-{day_part}-{secrets.token_hex(4).upper()}"


def init_db(db_path: Path | None = None, seed: bool | None = None) -> None:
    """Create schema, enforce integrity & immutability triggers, and optionally seed demo data."""
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS shelters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                shelter_type TEXT NOT NULL DEFAULT 'Community Shelter',
                address TEXT NOT NULL,
                contact_person TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                resident_count INTEGER NOT NULL DEFAULT 0 CHECK (resident_count >= 0),
                preferred_languages TEXT NOT NULL DEFAULT 'English',
                dietary_notes TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'staff', 'shelter')),
                shelter_id INTEGER REFERENCES shelters(id) ON DELETE SET NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS donors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                is_anonymous INTEGER NOT NULL DEFAULT 0 CHECK (is_anonymous IN (0, 1)),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS donations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_number TEXT NOT NULL UNIQUE,
                donor_id INTEGER NOT NULL REFERENCES donors(id) ON DELETE RESTRICT,
                donation_date TEXT NOT NULL,
                collection_drive TEXT NOT NULL DEFAULT 'General Walk-In',
                notes TEXT NOT NULL DEFAULT '',
                logged_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS inventory_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donation_id INTEGER REFERENCES donations(id) ON DELETE SET NULL,
                batch_code TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL CHECK (category IN ('groceries', 'clothes', 'books')),
                name TEXT NOT NULL,
                quantity_received REAL NOT NULL CHECK (quantity_received > 0),
                quantity_available REAL NOT NULL CHECK (quantity_available >= 0),
                unit TEXT NOT NULL,
                storage_location TEXT NOT NULL,
                condition TEXT NOT NULL CHECK (condition IN ('new', 'good', 'fair', 'needs_washing', 'damaged', 'expired')),
                min_threshold REAL NOT NULL DEFAULT 0 CHECK (min_threshold >= 0),
                -- Grocery fields
                expiry_date TEXT,
                is_staple INTEGER NOT NULL DEFAULT 0 CHECK (is_staple IN (0, 1)),
                -- Clothing fields
                clothing_size TEXT,
                clothing_gender TEXT,
                wash_status TEXT,
                senior_friendly INTEGER NOT NULL DEFAULT 0 CHECK (senior_friendly IN (0, 1)),
                -- Book fields
                book_language TEXT,
                book_genre TEXT,
                large_print INTEGER NOT NULL DEFAULT 0 CHECK (large_print IN (0, 1)),
                notes TEXT NOT NULL DEFAULT '',
                received_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_items_category ON inventory_items(category);
            CREATE INDEX IF NOT EXISTS idx_items_expiry ON inventory_items(expiry_date);
            CREATE INDEX IF NOT EXISTS idx_items_name ON inventory_items(name COLLATE NOCASE);

            CREATE TABLE IF NOT EXISTS stock_thresholds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL CHECK (category IN ('groceries', 'clothes', 'books')),
                item_name TEXT NOT NULL COLLATE NOCASE,
                unit TEXT NOT NULL DEFAULT 'kg',
                min_quantity REAL NOT NULL CHECK (min_quantity >= 0),
                updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(category, item_name)
            );

            CREATE TABLE IF NOT EXISTS wishlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shelter_id INTEGER NOT NULL REFERENCES shelters(id) ON DELETE CASCADE,
                category TEXT NOT NULL CHECK (category IN ('groceries', 'clothes', 'books')),
                item_description TEXT NOT NULL,
                quantity_needed REAL NOT NULL CHECK (quantity_needed > 0),
                unit TEXT NOT NULL DEFAULT 'units',
                priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
                target_month TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'partially_fulfilled', 'fulfilled', 'cancelled')),
                submitted_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dispatches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                manifest_number TEXT NOT NULL UNIQUE,
                shelter_id INTEGER NOT NULL REFERENCES shelters(id) ON DELETE RESTRICT,
                status TEXT NOT NULL CHECK (status IN (
                    'pending_approval', 'approved', 'packed', 'delivered', 'confirmed', 'rejected', 'cancelled'
                )),
                stock_deducted INTEGER NOT NULL DEFAULT 0 CHECK (stock_deducted IN (0, 1)),
                requested_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                approved_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                approved_at TEXT,
                packed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                packed_at TEXT,
                volunteer_name TEXT NOT NULL DEFAULT '',
                delivery_date TEXT,
                recipient_name TEXT NOT NULL DEFAULT '',
                recipient_signature TEXT NOT NULL DEFAULT '',
                handover_notes TEXT NOT NULL DEFAULT '',
                confirmed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                confirmed_at TEXT,
                confirmation_notes TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dispatch_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dispatch_id INTEGER NOT NULL REFERENCES dispatches(id) ON DELETE CASCADE,
                inventory_item_id INTEGER NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
                quantity REAL NOT NULL CHECK (quantity > 0),
                UNIQUE(dispatch_id, inventory_item_id)
            );

            -- Immutable read-only transaction log for complete auditability
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tx_type TEXT NOT NULL CHECK (tx_type IN ('IN', 'OUT', 'DAMAGED', 'EXPIRED')),
                inventory_item_id INTEGER REFERENCES inventory_items(id) ON DELETE SET NULL,
                batch_code TEXT NOT NULL,
                item_name TEXT NOT NULL,
                category TEXT NOT NULL,
                quantity_change REAL NOT NULL,
                quantity_after REAL NOT NULL CHECK (quantity_after >= 0),
                unit TEXT NOT NULL,
                reference_type TEXT NOT NULL,
                reference_id INTEGER,
                reference_code TEXT NOT NULL DEFAULT '',
                actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                actor_name TEXT NOT NULL DEFAULT 'System',
                reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_tx_type ON transactions(tx_type);
            CREATE INDEX IF NOT EXISTS idx_tx_created ON transactions(created_at);

            -- Prevent silent modification or deletion of audit transactions at DB engine level
            CREATE TRIGGER IF NOT EXISTS prevent_transaction_update
            BEFORE UPDATE ON transactions
            BEGIN
                SELECT RAISE(ABORT, 'Audit transactions are immutable and cannot be updated.');
            END;

            CREATE TRIGGER IF NOT EXISTS prevent_transaction_delete
            BEFORE DELETE ON transactions
            BEGIN
                SELECT RAISE(ABORT, 'Audit transactions are immutable and cannot be deleted.');
            END;
            """
        )

        should_seed = SEED_DEMO_DATA if seed is None else seed
        if should_seed:
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if user_count == 0:
                _seed_demo_data(conn)
    finally:
        conn.close()


def _seed_demo_data(conn: sqlite3.Connection) -> None:
    """Populate realistic sample data demonstrating every functional module."""
    now = utc_now_iso()
    today = date.today()
    month_str = today.strftime("%Y-%m")

    def iso_offset(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    admin_pw = os.environ.get("DEMO_ADMIN_PASSWORD") or "Admin@123"
    staff_pw = os.environ.get("DEMO_STAFF_PASSWORD") or "Staff@123"
    shelter_pw = os.environ.get("DEMO_SHELTER_PASSWORD") or "Shelter@123"

    with transaction(conn):
        # Shelters & Old-Age Homes
        shelters = [
            (
                "Silver Oak Old-Age Home",
                "Old-Age Home",
                "42 Residency Road, East Ward",
                "Meera Nair",
                "+91 98450 11223",
                "care@silveroakhome.org",
                48,
                "English, Hindi, Malayalam",
                "Low-sugar staples, soft grains, lactose-free milk preferred.",
                1,
                now,
            ),
            (
                "Hope Haven Family Shelter",
                "Family Shelter",
                "18 Market Lane, Central District",
                "David Fernandez",
                "+91 98451 44556",
                "intake@hopehaven.org",
                72,
                "English, Hindi, Marathi",
                "Family-size grocery packs; children's books welcome.",
                1,
                now,
            ),
            (
                "Sunrise Senior Care Centre",
                "Old-Age Home",
                "9 Garden Avenue, North Block",
                "Sunita Deshmukh",
                "+91 98452 77889",
                "coordinator@sunrisecare.org",
                36,
                "Marathi, Hindi, English",
                "Large-print regional books & warm cotton/woolwear.",
                1,
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO shelters (
                name, shelter_type, address, contact_person, phone, email,
                resident_count, preferred_languages, dietary_notes, active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            shelters,
        )
        silver_oak_id = conn.execute("SELECT id FROM shelters WHERE name = ?", ("Silver Oak Old-Age Home",)).fetchone()[0]
        hope_haven_id = conn.execute("SELECT id FROM shelters WHERE name = ?", ("Hope Haven Family Shelter",)).fetchone()[0]
        sunrise_id = conn.execute("SELECT id FROM shelters WHERE name = ?", ("Sunrise Senior Care Centre",)).fetchone()[0]

        # Users (all 3 core roles with salted PBKDF2-HMAC-SHA256 hashes)
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role, shelter_id, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            ("Aarav Kulkarni", "admin@donationtracker.org", hash_password(admin_pw), "admin", None, now),
        )
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role, shelter_id, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            ("Priya Sharma", "volunteer@donationtracker.org", hash_password(staff_pw), "staff", None, now),
        )
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role, shelter_id, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            ("Meera Nair", "shelter@silveroakhome.org", hash_password(shelter_pw), "shelter", silver_oak_id, now),
        )

        admin_id = conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()[0]
        staff_id = conn.execute("SELECT id FROM users WHERE role = 'staff'").fetchone()[0]
        shelter_user_id = conn.execute("SELECT id FROM users WHERE role = 'shelter'").fetchone()[0]

        # Donors (including an anonymous walk-in donor)
        donor_rows = [
            ("Rohan Verma", "+91 98200 33110", "rohan.verma@example.com", 0, now),
            ("GreenField Community Market", "+91 98201 88442", "donations@greenfieldmarket.org", 0, now),
            ("Anonymous Walk-In", "", "", 1, now),
            ("St. Xavier's Alumni Book Club", "+91 98202 55661", "books@xavieralumni.org", 0, now),
        ]
        conn.executemany(
            "INSERT INTO donors (name, phone, email, is_anonymous, created_at) VALUES (?, ?, ?, ?, ?)",
            donor_rows,
        )
        d1 = conn.execute("SELECT id FROM donors WHERE name = 'Rohan Verma'").fetchone()[0]
        d2 = conn.execute("SELECT id FROM donors WHERE name = 'GreenField Community Market'").fetchone()[0]
        d3 = conn.execute("SELECT id FROM donors WHERE is_anonymous = 1").fetchone()[0]
        d4 = conn.execute("SELECT id FROM donors WHERE name LIKE 'St. Xavier%'").fetchone()[0]

        # Donations (receipts)
        donations = [
            ("REC-2026-0001", d2, iso_offset(-12), "Winter Pantry Drive", "Dry staples and dairy packs.", staff_id, now),
            ("REC-2026-0002", d1, iso_offset(-6), "Warmth For Seniors", "Cleaned winter jackets & shawls.", staff_id, now),
            ("REC-2026-0003", d3, iso_offset(-3), "Walk-In Drop", "Drop-off box left at front desk.", staff_id, now),
            ("REC-2026-0004", d4, iso_offset(-2), "Read & Share Drive", "Assorted regional and large-print books.", staff_id, now),
        ]
        conn.executemany(
            """
            INSERT INTO donations (
                receipt_number, donor_id, donation_date, collection_drive, notes, logged_by_user_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            donations,
        )
        rec1 = conn.execute("SELECT id FROM donations WHERE receipt_number = 'REC-2026-0001'").fetchone()[0]
        rec2 = conn.execute("SELECT id FROM donations WHERE receipt_number = 'REC-2026-0002'").fetchone()[0]
        rec3 = conn.execute("SELECT id FROM donations WHERE receipt_number = 'REC-2026-0003'").fetchone()[0]
        rec4 = conn.execute("SELECT id FROM donations WHERE receipt_number = 'REC-2026-0004'").fetchone()[0]

        # Configurable staple low-stock thresholds (managed by Admin)
        thresholds = [
            ("groceries", "Basmati Rice", "kg", 25.0, admin_id, now),
            ("groceries", "Cooking Oil", "liters", 15.0, admin_id, now),
            ("groceries", "Rolled Oats", "kg", 10.0, admin_id, now),
            ("groceries", "Toor Dal (Lentils)", "kg", 20.0, admin_id, now),
        ]
        conn.executemany(
            """
            INSERT INTO stock_thresholds (category, item_name, unit, min_quantity, updated_by_user_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            thresholds,
        )

        # Inventory Items (covering all categories, 14-day & 30-day expiry warnings, low-stock staples, unwashed clothes, large-print books)
        seed_items = [
            # Groceries
            dict(
                donation_id=rec1, batch_code="GRC-20261207-101A", category="groceries",
                name="Basmati Rice", qty=45.0, avail=18.0, unit="kg",
                loc="Rack A1 - Grocery Staples", condition="new", min_threshold=25.0,
                expiry_date=iso_offset(180), is_staple=1,
                received_date=iso_offset(-12), notes="Fortified long-grain rice; low stock after recent run.",
            ),
            dict(
                donation_id=rec1, batch_code="GRC-20261207-102B", category="groceries",
                name="Cooking Oil", qty=20.0, avail=12.0, unit="liters",
                loc="Rack A2 - Oils & Liquids", condition="new", min_threshold=15.0,
                expiry_date=iso_offset(240), is_staple=1,
                received_date=iso_offset(-12), notes="Refined sunflower oil 1L bottles.",
            ),
            dict(
                donation_id=rec1, batch_code="GRC-20261207-103C", category="groceries",
                name="UHT Toned Milk", qty=24.0, avail=16.0, unit="liters",
                loc="Rack A3 - Chilled/Short-Life", condition="good", min_threshold=10.0,
                expiry_date=iso_offset(9), is_staple=1,
                received_date=iso_offset(-12), notes="Prioritize for next old-age home dispatch.",
            ),
            dict(
                donation_id=rec1, batch_code="GRC-20261207-104D", category="groceries",
                name="Rolled Oats", qty=14.0, avail=14.0, unit="kg",
                loc="Rack A1 - Grocery Staples", condition="new", min_threshold=10.0,
                expiry_date=iso_offset(23), is_staple=1,
                received_date=iso_offset(-12), notes="Soft cooking oats suitable for seniors.",
            ),
            dict(
                donation_id=rec3, batch_code="GRC-20261216-105E", category="groceries",
                name="Whole Wheat Biscuits", qty=18.0, avail=18.0, unit="packs",
                loc="Rack A3 - Short-Life", condition="good", min_threshold=5.0,
                expiry_date=iso_offset(11), is_staple=0,
                received_date=iso_offset(-3), notes="Low-sugar tea packs.",
            ),
            dict(
                donation_id=rec1, batch_code="GRC-20261207-106F", category="groceries",
                name="Toor Dal (Lentils)", qty=30.0, avail=30.0, unit="kg",
                loc="Rack A1 - Grocery Staples", condition="new", min_threshold=20.0,
                expiry_date=iso_offset(150), is_staple=1,
                received_date=iso_offset(-12), notes="Sealed 2kg pouches.",
            ),
            # Clothes
            dict(
                donation_id=rec2, batch_code="CLT-20261213-201A", category="clothes",
                name="Fleece Button-Front Shawls", qty=20.0, avail=14.0, unit="pieces",
                loc="Rack B1 - Senior Warmwear", condition="good", min_threshold=5.0,
                clothing_size="Free Size", clothing_gender="Unisex",
                wash_status="Washed & Ready", senior_friendly=1,
                received_date=iso_offset(-6), notes="Easy-wear wrap shawls for elderly residents.",
            ),
            dict(
                donation_id=rec2, batch_code="CLT-20261213-202B", category="clothes",
                name="Cotton Kurtas & Shirts", qty=15.0, avail=15.0, unit="pieces",
                loc="Rack B2 - Adult Apparel", condition="good", min_threshold=0.0,
                clothing_size="L", clothing_gender="Men",
                wash_status="Washed & Ready", senior_friendly=1,
                received_date=iso_offset(-6), notes="Breathable cotton, pressed and folded.",
            ),
            dict(
                donation_id=rec3, batch_code="CLT-20261216-203C", category="clothes",
                name="Winter Sweaters (Assorted)", qty=12.0, avail=12.0, unit="pieces",
                loc="Bin B4 - Laundry Hold", condition="needs_washing", min_threshold=0.0,
                clothing_size="M", clothing_gender="Women",
                wash_status="Needs Washing", senior_friendly=0,
                received_date=iso_offset(-3), notes="Hold in laundry bin; blocked from dispatch until washed.",
            ),
            dict(
                donation_id=rec2, batch_code="CLT-20261213-204D", category="clothes",
                name="Children's Thermal Tops", qty=16.0, avail=16.0, unit="pieces",
                loc="Rack B3 - Kids Apparel", condition="new", min_threshold=5.0,
                clothing_size="Kids", clothing_gender="Kids",
                wash_status="Washed & Ready", senior_friendly=0,
                received_date=iso_offset(-6), notes="Assorted ages 6-12.",
            ),
            # Books
            dict(
                donation_id=rec4, batch_code="BKS-20261217-301A", category="books",
                name="Classic Marathi Short Stories", qty=18.0, avail=18.0, unit="books",
                loc="Shelf C1 - Regional Languages", condition="good", min_threshold=0.0,
                book_language="Marathi", book_genre="Fiction", large_print=1, senior_friendly=1,
                received_date=iso_offset(-2), notes="16pt large print edition for seniors.",
            ),
            dict(
                donation_id=rec4, batch_code="BKS-20261217-302B", category="books",
                name="Hindi Devotional & Poetry Set", qty=14.0, avail=14.0, unit="books",
                loc="Shelf C1 - Regional Languages", condition="good", min_threshold=0.0,
                book_language="Hindi", book_genre="Devotional", large_print=1, senior_friendly=1,
                received_date=iso_offset(-2), notes="Hardcover large-print volumes.",
            ),
            dict(
                donation_id=rec4, batch_code="BKS-20261217-303C", category="books",
                name="Illustrated Children's Storybooks", qty=25.0, avail=25.0, unit="books",
                loc="Shelf C2 - Children & Youth", condition="good", min_threshold=0.0,
                book_language="English", book_genre="Children", large_print=0, senior_friendly=0,
                received_date=iso_offset(-2), notes="Ages 5-10 reading level.",
            ),
        ]

        rec_code_map = {
            rec1: "REC-2026-0001",
            rec2: "REC-2026-0002",
            rec3: "REC-2026-0003",
            rec4: "REC-2026-0004",
        }

        for item in seed_items:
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
                    item["donation_id"], item["batch_code"], item["category"], item["name"],
                    item["qty"], item["avail"], item["unit"], item["loc"], item["condition"],
                    item["min_threshold"], item.get("expiry_date"), item.get("is_staple", 0),
                    item.get("clothing_size"), item.get("clothing_gender"), item.get("wash_status"),
                    item.get("senior_friendly", 0), item.get("book_language"), item.get("book_genre"),
                    item.get("large_print", 0), item.get("notes", ""), item["received_date"], now, now,
                ),
            )
            item_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            # Immutable IN transaction for initial receipt
            conn.execute(
                """
                INSERT INTO transactions (
                    tx_type, inventory_item_id, batch_code, item_name, category,
                    quantity_change, quantity_after, unit, reference_type, reference_id,
                    reference_code, actor_user_id, actor_name, reason, created_at
                ) VALUES ('IN', ?, ?, ?, ?, ?, ?, ?, 'donation', ?, ?, ?, 'Priya Sharma', 'Initial donation intake', ?)
                """,
                (
                    item_id, item["batch_code"], item["name"], item["category"],
                    item["qty"], item["qty"], item["unit"], item["donation_id"],
                    rec_code_map[item["donation_id"]], staff_id, f"{item['received_date']}T10:00:00+00:00",
                ),
            )

        # Wishlists
        wishlists = [
            (silver_oak_id, "groceries", "Low-sugar biscuits & UHT milk", 12, "packs", "urgent", month_str, "Afternoon tea supplies for 48 residents.", "open", shelter_user_id, now, now),
            (silver_oak_id, "books", "Large-print Hindi or Malayalam stories", 10, "books", "medium", month_str, "Library refresh for recreation room.", "open", shelter_user_id, now, now),
            (hope_haven_id, "groceries", "Basmati Rice & Toor Dal", 30, "kg", "high", month_str, "Monthly family kitchen ration.", "open", admin_id, now, now),
            (sunrise_id, "clothes", "Senior-friendly warm shawls", 15, "pieces", "high", month_str, "Evening courtyard warmth.", "open", admin_id, now, now),
        ]
        conn.executemany(
            """
            INSERT INTO wishlists (
                shelter_id, category, item_description, quantity_needed, unit, priority,
                target_month, notes, status, submitted_by_user_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            wishlists,
        )

        # One completed & confirmed dispatch (matching the deducted quantities above)
        rice_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'GRC-20261207-101A'").fetchone()[0]
        oil_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'GRC-20261207-102B'").fetchone()[0]
        milk_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'GRC-20261207-103C'").fetchone()[0]
        shawl_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'CLT-20261213-201A'").fetchone()[0]

        conn.execute(
            """
            INSERT INTO dispatches (
                manifest_number, shelter_id, status, stock_deducted,
                requested_by_user_id, approved_by_user_id, approved_at,
                packed_by_user_id, packed_at, volunteer_name, delivery_date,
                recipient_name, recipient_signature, handover_notes,
                confirmed_by_user_id, confirmed_at, confirmation_notes,
                notes, created_at, updated_at
            ) VALUES (?, ?, 'confirmed', 1, ?, ?, ?, ?, ?, 'Priya Sharma', ?, 'Meera Nair', 'Meera Nair', ?, ?, ?, 'All seals intact and counted.', 'Monthly staple and shawl run.', ?, ?)
            """,
            (
                "DSP-2026-0001", silver_oak_id, staff_id, admin_id, f"{iso_offset(-4)}T09:00:00+00:00",
                staff_id, f"{iso_offset(-4)}T11:00:00+00:00", iso_offset(-4),
                "Delivered directly to kitchen and linen store.", shelter_user_id,
                f"{iso_offset(-4)}T15:30:00+00:00", f"{iso_offset(-5)}T08:30:00+00:00", f"{iso_offset(-4)}T15:30:00+00:00",
            ),
        )
        dsp1_id = conn.execute("SELECT id FROM dispatches WHERE manifest_number = 'DSP-2026-0001'").fetchone()[0]

        out_entries = [
            (rice_id, "GRC-20261207-101A", "Basmati Rice", "groceries", 27.0, 18.0, "kg"),
            (oil_id, "GRC-20261207-102B", "Cooking Oil", "groceries", 8.0, 12.0, "liters"),
            (milk_id, "GRC-20261207-103C", "UHT Toned Milk", "groceries", 8.0, 16.0, "liters"),
            (shawl_id, "CLT-20261213-201A", "Fleece Button-Front Shawls", "clothes", 6.0, 14.0, "pieces"),
        ]
        for item_id, bcode, name, cat, qty, after, unit in out_entries:
            conn.execute(
                "INSERT INTO dispatch_items (dispatch_id, inventory_item_id, quantity) VALUES (?, ?, ?)",
                (dsp1_id, item_id, qty),
            )
            conn.execute(
                """
                INSERT INTO transactions (
                    tx_type, inventory_item_id, batch_code, item_name, category,
                    quantity_change, quantity_after, unit, reference_type, reference_id,
                    reference_code, actor_user_id, actor_name, reason, created_at
                ) VALUES ('OUT', ?, ?, ?, ?, ?, ?, ?, 'dispatch', ?, 'DSP-2026-0001', ?, 'Priya Sharma', 'Dispatched to Silver Oak Old-Age Home', ?)
                """,
                (item_id, bcode, name, cat, -qty, after, unit, dsp1_id, staff_id, f"{iso_offset(-4)}T11:00:00+00:00"),
            )

        # One pending approval dispatch (stock NOT deducted yet!)
        marathi_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'BKS-20261217-301A'").fetchone()[0]
        oats_id = conn.execute("SELECT id FROM inventory_items WHERE batch_code = 'GRC-20261207-104D'").fetchone()[0]
        conn.execute(
            """
            INSERT INTO dispatches (
                manifest_number, shelter_id, status, stock_deducted,
                requested_by_user_id, notes, created_at, updated_at
            ) VALUES ('DSP-2026-0002', ?, 'pending_approval', 0, ?, 'Awaiting admin approval before packing.', ?, ?)
            """,
            (sunrise_id, staff_id, now, now),
        )
        dsp2_id = conn.execute("SELECT id FROM dispatches WHERE manifest_number = 'DSP-2026-0002'").fetchone()[0]
        conn.execute(
            "INSERT INTO dispatch_items (dispatch_id, inventory_item_id, quantity) VALUES (?, ?, ?)",
            (dsp2_id, oats_id, 6.0),
        )
        conn.execute(
            "INSERT INTO dispatch_items (dispatch_id, inventory_item_id, quantity) VALUES (?, ?, ?)",
            (dsp2_id, marathi_id, 8.0),
        )
