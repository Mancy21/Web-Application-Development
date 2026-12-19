"""Automated end-to-end tests for Donation Inventory Tracker API & DB integrity."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

# Point backend config at an isolated temporary database BEFORE importing backend.db/routes
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_PATH"] = str(Path(_TMP_DIR.name) / "test.db")
os.environ["SEED_DEMO_DATA"] = "true"

from backend import db, routes  # noqa: E402


class DonationTrackerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db.init_db(Path(os.environ["DATABASE_PATH"]), seed=True)
        _, cls.admin_tok = routes.handle_login({"email": "admin@donationtracker.org", "password": "Admin@123"})
        _, cls.staff_tok = routes.handle_login({"email": "volunteer@donationtracker.org", "password": "Staff@123"})
        _, cls.shelter_tok = routes.handle_login({"email": "shelter@silveroakhome.org", "password": "Shelter@123"})
        cls.admin = routes.get_user_by_token(cls.admin_tok)
        cls.staff = routes.get_user_by_token(cls.staff_tok)
        cls.shelter = routes.get_user_by_token(cls.shelter_tok)

    @classmethod
    def tearDownClass(cls) -> None:
        _TMP_DIR.cleanup()

    def _call(self, method: str, path: str, body: dict | None = None, user=None, query: dict | None = None):
        return routes.dispatch_api(method, path, query or {}, body or {}, user)

    def test_01_auth_and_invalid_login(self) -> None:
        status, _, data, _ = self._call("GET", "/api/dashboard", user=None)
        self.assertEqual(status, 401)
        status, _, _, _ = self._call("POST", "/api/auth/login", {"email": "admin@donationtracker.org", "password": "wrong"})
        self.assertEqual(status, 401)

    def test_02_rbac_and_donor_pii_masking(self) -> None:
        # Staff cannot read audit log or set thresholds
        st, _, _, _ = self._call("GET", "/api/transactions", user=self.staff)
        self.assertEqual(st, 403)
        st, _, _, _ = self._call("POST", "/api/thresholds", {"category": "groceries", "item_name": "Salt", "min_quantity": 5}, user=self.staff)
        self.assertEqual(st, 403)
        # Shelter cannot log donations or view donors
        st, _, _, _ = self._call("GET", "/api/donors", user=self.shelter)
        self.assertEqual(st, 403)
        # Donor contact details visible to Admin, masked for Staff
        st_a, _, admin_donors, _ = self._call("GET", "/api/donors", user=self.admin)
        st_s, _, staff_donors, _ = self._call("GET", "/api/donors", user=self.staff)
        self.assertEqual(st_a, 200)
        self.assertEqual(st_s, 200)
        a_rohan = next(d for d in admin_donors["donors"] if d["name"] == "Rohan Verma")
        s_rohan = next(d for d in staff_donors["donors"] if d["name"] == "Rohan Verma")
        self.assertIn("@", a_rohan["email"])
        self.assertEqual(s_rohan["email"], "Restricted (Admin only)")
        self.assertTrue(s_rohan["pii_masked"])

    def test_03_input_validation_blocks_bad_entries(self) -> None:
        past_date = (date.today() - timedelta(days=2)).isoformat()
        # Past expiry blocked
        st, _, err, _ = self._call(
            "POST",
            "/api/donations",
            {
                "donor": {"is_anonymous": True},
                "items": [{"category": "groceries", "name": "Yogurt", "quantity": 2, "unit": "kg", "expiry_date": past_date, "storage_location": "Rack A"}],
            },
            user=self.staff,
        )
        self.assertEqual(st, 400)
        self.assertIn("past expiry", err["error"].lower())

        # Zero quantity blocked
        st, _, _, _ = self._call(
            "POST",
            "/api/donations",
            {
                "donor": {"is_anonymous": True},
                "items": [{"category": "books", "name": "Novel", "quantity": 0, "book_language": "English", "book_genre": "Fiction", "storage_location": "Shelf C"}],
            },
            user=self.staff,
        )
        self.assertEqual(st, 400)

        # Unwashed clothing marked ready_for_dispatch blocked
        st, _, _, _ = self._call(
            "POST",
            "/api/donations",
            {
                "donor": {"is_anonymous": True},
                "items": [{
                    "category": "clothes", "name": "Coat", "quantity": 3, "clothing_size": "L",
                    "clothing_gender": "Men", "wash_status": "Needs Washing",
                    "ready_for_dispatch": True, "storage_location": "Bin B",
                }],
            },
            user=self.staff,
        )
        self.assertEqual(st, 400)

    def test_04_dynamic_intake_and_receipt_pdf(self) -> None:
        future_exp = (date.today() + timedelta(days=10)).isoformat()
        st, _, res, _ = self._call(
            "POST",
            "/api/donations",
            {
                "donor": {"is_anonymous": False, "name": "Test Donor", "phone": "+91 90000 12345", "email": "testdonor@example.com"},
                "collection_drive": "Test Drive",
                "items": [
                    {"category": "groceries", "name": "Fresh Bread Packs", "quantity": 10, "unit": "packs", "expiry_date": future_exp, "storage_location": "Rack A9", "batch_code": "TST-EXP-001"},
                    {"category": "clothes", "name": "Woolen Caps", "quantity": 5, "clothing_size": "Free Size", "clothing_gender": "Unisex", "wash_status": "Washed & Ready", "senior_friendly": True, "storage_location": "Rack B9", "batch_code": "TST-CLT-001"},
                ],
            },
            user=self.staff,
        )
        self.assertEqual(st, 201)
        donation_id = res["donation"]["id"]
        st_pdf, ct_pdf, pdf_bytes, _ = self._call("GET", f"/api/donations/{donation_id}/receipt.pdf", user=self.staff)
        self.assertEqual(st_pdf, 200)
        self.assertEqual(ct_pdf, "application/pdf")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))

    def test_05_alerts_and_unwashed_dispatch_block(self) -> None:
        st, _, alerts, _ = self._call("GET", "/api/inventory/alerts", user=self.admin)
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(alerts["expiring_14"]), 1)
        self.assertGreaterEqual(len(alerts["expiring_30"]), 1)
        self.assertGreaterEqual(len(alerts["low_stock"]), 1)

        # Grab the seeded unwashed sweater batch and verify dispatch creation rejects it
        st, _, inv, _ = self._call("GET", "/api/inventory", user=self.staff, query={"alert": ["needs_washing"]})
        self.assertEqual(st, 200)
        unwashed_id = inv["items"][0]["id"]
        st_dsp, _, err, _ = self._call(
            "POST",
            "/api/dispatches",
            {"shelter_id": 1, "items": [{"inventory_item_id": unwashed_id, "quantity": 1}]},
            user=self.staff,
        )
        self.assertEqual(st_dsp, 400)
        self.assertIn("unwashed", err["error"].lower())

    def test_06_dispatch_deducts_stock_only_on_pack_and_prevents_double_deduct(self) -> None:
        st, _, inv, _ = self._call("GET", "/api/inventory", user=self.admin, query={"q": ["TST-CLT-001"]})
        item_id = inv["items"][0]["id"]
        before_qty = inv["items"][0]["quantity_available"]

        # Create pending dispatch -> stock MUST remain unchanged
        st, _, created, _ = self._call(
            "POST",
            "/api/dispatches",
            {"shelter_id": 1, "items": [{"inventory_item_id": item_id, "quantity": 2}]},
            user=self.staff,
        )
        self.assertEqual(st, 201)
        dsp_id = created["dispatch"]["id"]
        _, _, inv_after_create, _ = self._call("GET", "/api/inventory", user=self.admin, query={"q": ["TST-CLT-001"]})
        self.assertEqual(inv_after_create["items"][0]["quantity_available"], before_qty)

        # Staff cannot approve
        st_forbid, _, _, _ = self._call("POST", f"/api/dispatches/{dsp_id}/approve", {}, user=self.staff)
        self.assertEqual(st_forbid, 403)

        # Admin approves -> stock STILL unchanged until packed/delivered
        st_app, _, _, _ = self._call("POST", f"/api/dispatches/{dsp_id}/approve", {}, user=self.admin)
        self.assertEqual(st_app, 200)
        _, _, inv_after_app, _ = self._call("GET", "/api/inventory", user=self.admin, query={"q": ["TST-CLT-001"]})
        self.assertEqual(inv_after_app["items"][0]["quantity_available"], before_qty)

        # Volunteer packs -> stock NOW deducts by 2
        st_pack, _, packed, _ = self._call("POST", f"/api/dispatches/{dsp_id}/pack", {"volunteer_name": "Priya"}, user=self.staff)
        self.assertEqual(st_pack, 200)
        self.assertEqual(packed["dispatch"]["stock_deducted"], 1)
        _, _, inv_after_pack, _ = self._call("GET", "/api/inventory", user=self.admin, query={"q": ["TST-CLT-001"]})
        self.assertEqual(inv_after_pack["items"][0]["quantity_available"], before_qty - 2)

        # Volunteer marks delivered -> must NOT double-deduct
        st_del, _, _, _ = self._call(
            "POST",
            f"/api/dispatches/{dsp_id}/deliver",
            {"delivery_date": date.today().isoformat(), "volunteer_name": "Priya", "recipient_name": "Meera Nair"},
            user=self.staff,
        )
        self.assertEqual(st_del, 200)
        _, _, inv_after_del, _ = self._call("GET", "/api/inventory", user=self.admin, query={"q": ["TST-CLT-001"]})
        self.assertEqual(inv_after_del["items"][0]["quantity_available"], before_qty - 2)

        # Shelter rep confirms receipt
        st_cnf, _, confirmed, _ = self._call(
            "POST",
            f"/api/dispatches/{dsp_id}/confirm",
            {"confirmation_notes": "Received intact"},
            user=self.shelter,
        )
        self.assertEqual(st_cnf, 200)
        self.assertEqual(confirmed["dispatch"]["status"], "confirmed")

        # Manifest PDF export works
        st_pdf, ct, pdf_data, _ = self._call("GET", f"/api/dispatches/{dsp_id}/manifest.pdf", user=self.shelter)
        self.assertEqual(st_pdf, 200)
        self.assertEqual(ct, "application/pdf")
        self.assertTrue(pdf_data.startswith(b"%PDF-1.4"))

    def test_07_immutable_transactions_and_exports(self) -> None:
        conn = db.get_connection()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE transactions SET reason = 'tampered' WHERE id = 1")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM transactions WHERE id = 1")
        finally:
            conn.close()

        st_csv, ct_csv, csv_bytes, _ = self._call("GET", "/api/reports/impact.csv", user=self.admin)
        self.assertEqual(st_csv, 200)
        self.assertIn("text/csv", ct_csv)
        self.assertIn(b"Total Collected", csv_bytes)

        st_pdf, ct_pdf, pdf_bytes, _ = self._call("GET", "/api/reports/impact.pdf", user=self.admin)
        self.assertEqual(st_pdf, 200)
        self.assertEqual(ct_pdf, "application/pdf")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
