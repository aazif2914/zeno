"""Gate 2 tests for Milestone I: dropshipping upgrade pack, safe auto-policy,
workspace-scoped reminders/rules, ops-risks API, and learned-fixes API.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error
import urllib.request

from zeno.memory import Memory


def _minimal_pdf(pages: list[str]) -> bytes:
    """Build a valid multi-page PDF with Helvetica text streams using pure Python."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder
    pages_id = add_obj(b"")  # placeholder
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: list[int] = []
    for text in pages:
        esc = (
            text.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        lines = esc.splitlines()
        ops = ["BT", "/F1 11 Tf", "50 750 Td", "14 TL"]
        for i, line in enumerate(lines):
            ops.append(f"({line}) Tj" if i == 0 else f"T* ({line}) Tj")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        content_id = add_obj(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _seed_po(mem: Memory, code: str, supplier: str, sku: str, qty: str, unit_cost: str,
             currency: str = "USD", due: str = "", confirmed: bool = True, received: str = "0") -> int:
    with mem._lock, mem.conn as db:
        oid = db.execute(
            "INSERT INTO supplier_orders(code,supplier,sku,qty,unit_cost,currency,due,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (code, supplier, sku, qty, unit_cost, currency, due, 1700000000.0),
        ).lastrowid
        if confirmed:
            db.execute(
                "INSERT INTO supplier_records(order_id,vendor,kind,reference,qty,total,approval_id,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (oid, supplier.casefold(), "confirm", code, "0", "0.00", oid * 100 + 1, 1700000001.0),
            )
        if Decimal(received) > 0:
            total = (Decimal(received) * Decimal(unit_cost)).quantize(Decimal("0.01"))
            db.execute(
                "INSERT INTO supplier_records(order_id,vendor,kind,reference,qty,total,approval_id,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (oid, supplier.casefold(), "receive", f"GR-{code}", received, str(total), oid * 100 + 2, 1700000002.0),
            )
    return int(oid)


class MultiLineInvoiceTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "zeno.db")
        self.addCleanup(self.mem.close)

    def test_parses_and_verifies_multiline_invoice_with_extras(self):
        from zeno.invoice_multiline import compare_with_orders, parse_invoice_text

        _seed_po(self.mem, "PO-101", "Northwind Supply", "SKU-A", "10", "12.50", "USD")
        _seed_po(self.mem, "PO-102", "Northwind Supply", "SKU-B", "4", "25.00", "USD")
        text = "\n".join([
            "Invoice: INV-9001",
            "Supplier: Northwind Supply",
            "PO: PO-101, PO-102",
            "Currency: USD",
            "Item: SKU-A | 10 | 12.50 | 125.00",
            "Item: SKU-B | 4 | 25.00 | 100.00",
            "Tax: 18.00",
            "Shipping: 15.00",
            "Discount: 8.00",
            "Total: 250.00",
        ])
        parsed = parse_invoice_text(text)
        self.assertEqual(parsed["subtotal"], "225.00")
        self.assertEqual(parsed["computed_total"], "250.00")
        self.assertEqual(parsed["issues"], [])

        report = compare_with_orders(self.mem, parsed)
        self.assertEqual(report["status"], "matched")
        self.assertEqual(report["issues"], [])
        self.assertEqual(len(report["orders"]), 2)

    def test_detects_arithmetic_and_po_discrepancies_and_refuses_currency_mix(self):
        from zeno.invoice_multiline import compare_with_orders, parse_invoice_text

        _seed_po(self.mem, "PO-201", "Northwind Supply", "SKU-A", "10", "12.50", "USD")
        bad_math = parse_invoice_text("\n".join([
            "Invoice: INV-9002",
            "Supplier: Northwind Supply",
            "PO: PO-201",
            "Currency: USD",
            "Item: SKU-A | 12 | 13.00 | 150.00",
            "Item: SKU-EXTRA | 1 | 5.00",
            "Total: 999.00",
        ]))
        self.assertTrue(any("line total" in i.lower() for i in bad_math["issues"]))
        self.assertTrue(any("total mismatch" in i.lower() for i in bad_math["issues"]))
        report = compare_with_orders(self.mem, bad_math)
        self.assertEqual(report["status"], "discrepancy")
        joined = " | ".join(report["issues"]).lower()
        self.assertIn("sku-a", joined)
        self.assertIn("sku-extra", joined)
        self.assertIn("qty", joined)
        self.assertIn("price", joined)

        wrong_ccy = parse_invoice_text("\n".join([
            "Invoice: INV-9003",
            "Supplier: Northwind Supply",
            "PO: PO-201",
            "Currency: EUR",
            "Item: SKU-A | 10 | 12.50",
            "Total: 125.00",
        ]))
        ccy_report = compare_with_orders(self.mem, wrong_ccy)
        self.assertEqual(ccy_report["status"], "discrepancy")
        self.assertTrue(any("currency" in i.lower() for i in ccy_report["issues"]))

    def test_rejects_invalid_headers_duplicates_and_secrets(self):
        from zeno.invoice_multiline import InvoiceError, parse_invoice_text

        for bad in (
            "Invoice: A\nSupplier: S\nPO: PO-1\nCurrency: USD\n",  # zero items
            "Invoice: A\nInvoice: B\nSupplier: S\nPO: PO-1\nCurrency: USD\nItem: X | 1 | 5.00\n",
            "Invoice: A\nSupplier: S\nPO: PO-1\nCurrency: USD\nItem: X | 1 | 5.00\nItem: X | 2 | 5.00\n",
            "Invoice: A\nSupplier: S\nPO: PO-1\nCurrency: USD\nItem: X | -1 | 5.00\n",
            "Invoice: A\nSupplier: S\nPO: PO-1\nCurrency: USD\nItem: X | 1 | 5.00\napi_key=sk-1234567890abcdef\n",
        ):
            with self.assertRaises(InvoiceError):
                parse_invoice_text(bad)

    def test_pdf_extraction_multipage_and_safety_refusals(self):
        from zeno.invoice_multiline import (
            InvoiceError,
            MAX_PDF_BYTES,
            compare_pdf_invoice,
            extract_pdf_text,
        )

        _seed_po(self.mem, "PO-301", "Northwind Supply", "SKU-1", "2", "40.00", "USD")
        pdf = self.root / "inv.pdf"
        pdf.write_bytes(_minimal_pdf([
            "Invoice: INV-PDF1\nSupplier: Northwind Supply\nPO: PO-301\nCurrency: USD",
            "Item: SKU-1 | 2 | 40.00\nTotal: 80.00",
        ]))
        res = compare_pdf_invoice(self.mem, pdf, base_dir=self.root)
        self.assertEqual(res["status"], "matched")

        blank_pdf = self.root / "scan.pdf"
        blank_pdf.write_bytes(_minimal_pdf(["   "]))
        with self.assertRaises(InvoiceError) as ctx:
            extract_pdf_text(blank_pdf, base_dir=self.root)
        self.assertIn("scanned", str(ctx.exception).lower())

        huge_pdf = self.root / "huge.pdf"
        huge_pdf.write_bytes(b"%PDF-1.4\n" + b"0" * (MAX_PDF_BYTES + 1))
        with self.assertRaises(InvoiceError):
            extract_pdf_text(huge_pdf, base_dir=self.root)

        other_dir = tempfile.TemporaryDirectory()
        self.addCleanup(other_dir.cleanup)
        outside = Path(other_dir.name) / "outside.pdf"
        outside.write_bytes(_minimal_pdf(["Invoice: INV-X"]))
        with self.assertRaises(InvoiceError):
            extract_pdf_text(outside, base_dir=self.root)

        txt = self.root / "notpdf.txt"
        txt.write_text("hello", encoding="utf-8")
        with self.assertRaises(InvoiceError):
            extract_pdf_text(txt, base_dir=self.root)

        fake_reader = MagicMock(is_encrypted=True, pages=[])
        with patch("pypdf.PdfReader", return_value=fake_reader):
            with self.assertRaises(InvoiceError) as enc:
                extract_pdf_text(pdf, base_dir=self.root)
        self.assertIn("encrypted", str(enc.exception).lower())

        # Over-page limit, corrupt PDF, secret-in-PDF, UNC path, null byte
        eleven_pages = self.root / "eleven.pdf"
        eleven_pages.write_bytes(_minimal_pdf([f"Page {i} content" for i in range(11)]))
        with self.assertRaises(InvoiceError):
            extract_pdf_text(eleven_pages, base_dir=self.root)

        corrupt = self.root / "corrupt.pdf"
        corrupt.write_bytes(b"%PDF-1.4\ngarbage-not-a-real-pdf")
        with self.assertRaises(InvoiceError):
            extract_pdf_text(corrupt, base_dir=self.root)

        secret_pdf = self.root / "secret.pdf"
        secret_pdf.write_bytes(_minimal_pdf(["Invoice: INV-S1\napi_key=sk-1234567890abcdef"]))
        with self.assertRaises(InvoiceError):
            extract_pdf_text(secret_pdf, base_dir=self.root)

        with self.assertRaises(InvoiceError):
            extract_pdf_text(r"\\evil-server\share\inv.pdf")
        with self.assertRaises(InvoiceError):
            extract_pdf_text(str(pdf) + "\x00.pdf")

    def test_duplicate_po_comma_decimals_overflow_and_explicit_empty_po_list(self):
        from zeno.invoice_multiline import InvoiceError, compare_with_orders, parse_invoice_text

        oid = _seed_po(self.mem, "PO-501", "Northwind Supply", "SKU-Z", "10", "12.50", "USD")
        # Duplicate PO code + numeric ID MUST NOT double-count expected qty from 10 -> 20
        dup_po = parse_invoice_text("\n".join([
            "Invoice: INV-DUP",
            "Supplier: Northwind Supply",
            f"PO: PO-501, PO-501, {oid}",
            "Currency: USD",
            "Item: SKU-Z | 20 | 12.50",
            "Total: 250.00",
        ]))
        self.assertEqual(dup_po["po_codes"], ["PO-501", str(oid)])
        dup_rep = compare_with_orders(self.mem, dup_po)
        self.assertEqual(dup_rep["status"], "discrepancy")
        self.assertTrue(any("qty discrepancy" in i.lower() for i in dup_rep["issues"]))

        # European decimal commas and malformed commas must be rejected (never scaled 100x)
        for bad_amt in ("12,50", "1,2,,3", "1,23.00"):
            with self.assertRaises(InvoiceError):
                parse_invoice_text(
                    f"Invoice: INV-C\nSupplier: S\nPO: PO-501\nCurrency: USD\nItem: SKU-Z | 1 | {bad_amt}\n"
                )
        # Valid US thousands grouping passes
        grouped = parse_invoice_text(
            "Invoice: INV-G\nSupplier: Northwind Supply\nPO: PO-501\nCurrency: USD\nItem: SKU-Z | 1 | 1,250.50\nTotal: 1,250.50\n"
        )
        self.assertEqual(grouped["computed_total"], "1250.50")

        # Huge numeric PO code does not raise OverflowError; trailing empty pipe rejected
        huge_po = parse_invoice_text(
            "Invoice: INV-BIG\nSupplier: Northwind Supply\nPO: 999999999999999999999999999999\nCurrency: USD\nItem: SKU-Z | 10 | 12.50\n"
        )
        huge_rep = compare_with_orders(self.mem, huge_po)
        self.assertEqual(huge_rep["status"], "discrepancy")
        self.assertTrue(any("not found" in i.lower() for i in huge_rep["issues"]))

        with self.assertRaises(InvoiceError):
            compare_with_orders(self.mem, dup_po, po_codes=[])
        with self.assertRaises(InvoiceError):
            parse_invoice_text(
                "Invoice: INV-T\nSupplier: S\nPO: PO-501\nCurrency: USD\nItem: SKU-Z | 1 | 5.00 | \n"
            )
        # Non-ASCII digits rejected even without commas
        with self.assertRaises(InvoiceError):
            parse_invoice_text(
                "Invoice: INV-AR\nSupplier: S\nPO: PO-501\nCurrency: USD\nItem: SKU-Z | \u0661\u0660 | \u0661\u0662.\u0665\u0660\n"
            )


class AutoPolicyTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "a.db")
        self.addCleanup(self.mem.close)
        self.other = Memory(self.root / "b.db")
        self.addCleanup(self.other.close)

    def test_defaults_off_and_rejects_dangerous_actions_and_bad_caps(self):
        from zeno import auto_policy

        pol = auto_policy.get_policy(self.mem)
        self.assertFalse(pol["enabled"])
        self.assertEqual(pol["actions"], [])
        self.assertEqual(pol["today_used"], 0)

        for bad_action in ("refund", "chargeback", "transfer", "ad_spend", "supplier_purchase", "send_email"):
            with self.assertRaises(auto_policy.PolicyError):
                auto_policy.update_policy(self.mem, enabled=True, actions=[bad_action])

        for bad_kwargs in (
            dict(enabled="yes"),
            dict(max_per_day=True),
            dict(max_per_day=-1),
            dict(max_per_day=51),
            dict(max_order_value="NaN"),
            dict(max_order_value="Infinity"),
            dict(max_order_value="-5.00"),
            dict(max_order_value="500.01"),
            dict(max_order_value=True),
            dict(currency="US"),
        ):
            with self.assertRaises(auto_policy.PolicyError):
                auto_policy.update_policy(self.mem, **bad_kwargs)

    def test_caps_pause_dry_run_undo_and_workspace_isolation(self):
        from zeno import auto_policy

        auto_policy.update_policy(
            self.mem,
            enabled=True,
            actions=["draft_tracking_reply", "hold_out_of_stock_order"],
            max_per_day=2,
            max_order_value="50.00",
            currency="USD",
        )
        # Other workspace remains default OFF
        self.assertFalse(auto_policy.get_policy(self.other)["enabled"])

        # Dry run consumes zero quota
        dry = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="20.00", currency="USD",
            reference="ORD-1", dry_run=True, now=1800000000.0,
        )
        self.assertTrue(dry["allowed"])
        self.assertEqual(auto_policy.get_policy(self.mem, now=1800000000.0)["today_used"], 0)

        # Currency & value cap enforcement
        self.assertEqual(
            auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="10.00", currency="INR", now=1800000000.0)["reason"],
            "currency_mismatch",
        )
        self.assertEqual(
            auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="50.01", currency="USD", now=1800000000.0)["reason"],
            "value_cap_exceeded",
        )

        # Two allowed actions hit daily cap
        first = auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="20.00", currency="USD", reference="ORD-1", now=1800000000.0)
        second = auto_policy.evaluate(self.mem, "hold_out_of_stock_order", order_value="30.00", currency="USD", reference="ORD-2", now=1800000001.0)
        self.assertTrue(first["allowed"] and second["allowed"])
        third = auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="10.00", currency="USD", reference="ORD-3", now=1800000002.0)
        self.assertFalse(third["allowed"])
        self.assertEqual(third["reason"], "daily_cap_reached")

        # Undo restores quota and rejects double-undo
        undone = auto_policy.undo(self.mem, first["undo_token"], now=1800000010.0)
        self.assertEqual(undone["status"], "undone")
        with self.assertRaises(auto_policy.PolicyError):
            auto_policy.undo(self.mem, first["undo_token"], now=1800000011.0)
        after = auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="10.00", currency="USD", reference="ORD-4", now=1800000012.0)
        self.assertTrue(after["allowed"])

        # Pause kill-switch overrides enabled policy
        self.mem.pause_automation(True)
        paused = auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="10.00", currency="USD", reference="ORD-5", now=1800000020.0)
        self.assertFalse(paused["allowed"])
        self.assertEqual(paused["reason"], "automation_paused")

        # Audit log is append-only (undone row preserved)
        log = auto_policy.get_policy(self.mem, now=1800000020.0)["log"]
        self.assertTrue(any(row["status"] == "undone" and row["reference"] == "ORD-1" for row in log))

        # Unknown / short undo tokens rejected
        for bad_tok in ("", "short", "a" * 32, None):
            with self.assertRaises(auto_policy.PolicyError):
                auto_policy.undo(self.mem, bad_tok)

    def test_idempotency_secret_masking_no_implicit_commit_and_validation_edges(self):
        from zeno import auto_policy

        # Non-ASCII digits, explicit None, and non-string currency rejected
        for bad in (
            dict(max_order_value="\u0661\u0662"),
            dict(max_per_day=None),
            dict(max_order_value=None),
            dict(enabled=None),
            dict(actions=None),
            dict(currency=123),
        ):
            with self.assertRaises(auto_policy.PolicyError):
                auto_policy.update_policy(self.mem, **bad)

        # Read-only get_policy MUST NOT implicitly commit an unrelated uncommitted write
        self.mem.conn.execute(
            "INSERT INTO facts(text, topic, source, created_at, hash) VALUES('tmp', 't', 's', 1.0, 'h-tmp')"
        )
        self.assertTrue(self.mem.conn.in_transaction)
        _ = auto_policy.get_policy(self.mem)
        self.assertTrue(self.mem.conn.in_transaction)
        self.mem.conn.rollback()

        auto_policy.update_policy(
            self.mem, enabled=True, actions=["draft_tracking_reply"],
            max_per_day=5, max_order_value="100.00", currency="USD",
        )
        # Concurrent-style partial update via second connection preserves earlier toggle
        second = Memory(self.root / "a.db")
        self.addCleanup(second.close)
        auto_policy.update_policy(second, enabled=False)
        merged = auto_policy.update_policy(self.mem, max_per_day=7)
        self.assertFalse(merged["enabled"])
        self.assertEqual(merged["max_per_day"], 7)

        # Re-enable and verify idempotency_key dedup + secret masking in audit log
        auto_policy.update_policy(self.mem, enabled=True)
        r1 = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="10.00", currency="USD",
            reference="ORD-IDEM", summary="note api_key=sk-1234567890abcdef",
            idempotency_key="retry-key-1", now=1800000100.0,
        )
        r2 = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="10.00", currency="USD",
            reference="ORD-IDEM", summary="note api_key=sk-1234567890abcdef",
            idempotency_key="retry-key-1", now=1800000101.0,
        )
        self.assertTrue(r1["allowed"])
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r1["log_id"], r2["log_id"])
        self.assertEqual(r2["today_used"], 1)
        row = auto_policy.get_policy(self.mem, now=1800000102.0)["log"][0]
        self.assertNotIn("sk-1234567890abcdef", row["summary"])

        # Re-opening DB preserves policy & log
        reopened = Memory(self.root / "a.db")
        self.addCleanup(reopened.close)
        self.assertTrue(auto_policy.get_policy(reopened, now=1800000102.0)["enabled"])
        self.assertEqual(auto_policy.get_policy(reopened, now=1800000102.0)["today_used"], 1)

        # Distinct secret-shaped idempotency keys MUST NOT collide via mask_secrets()
        k1 = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="10.00", currency="USD",
            reference="ORD-OTP1", idempotency_key="otp=1234", now=1800000200.0,
        )
        k2 = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="10.00", currency="USD",
            reference="ORD-OTP2", idempotency_key="otp=9999", now=1800000201.0,
        )
        self.assertTrue(k1["allowed"] and k2["allowed"])
        self.assertNotEqual(k1["log_id"], k2["log_id"])

        # Raw secret-shaped key is NOT persisted plaintext in auto_policy_log.idempotency_key
        raw_idem = self.mem.conn.execute(
            "SELECT idempotency_key FROM auto_policy_log WHERE id=?", (k1["log_id"],)
        ).fetchone()[0]
        self.assertTrue(raw_idem.startswith("sha256:"))
        self.assertNotIn("otp=1234", raw_idem)

        # Reusing an idempotency key with different action/value/currency fails closed
        for bad_kwargs in (
            dict(action="hold_out_of_stock_order", order_value="10.00", currency="USD"),
            dict(action="draft_tracking_reply", order_value="11.00", currency="USD"),
            dict(action="draft_tracking_reply", order_value="10.00", currency="EUR"),
        ):
            mismatch = auto_policy.evaluate(
                self.mem, reference="ORD-OTP1", idempotency_key="otp=1234", now=1800000202.0, **bad_kwargs
            )
            self.assertFalse(mismatch["allowed"])
            self.assertEqual(mismatch["reason"], "duplicate_payload_mismatch")

        # Reusing an idempotency key after undo stays rejected as duplicate
        auto_policy.undo(self.mem, k1["undo_token"], now=1800000203.0)
        reused = auto_policy.evaluate(
            self.mem, "draft_tracking_reply", order_value="10.00", currency="USD",
            reference="ORD-OTP1", idempotency_key="otp=1234", now=1800000204.0,
        )
        self.assertFalse(reused["allowed"])
        self.assertTrue(reused["duplicate"])

        # Unrelated open transaction is NOT silently committed by update_policy/evaluate/undo
        self.mem.conn.execute(
            "INSERT INTO facts(text, topic, source, created_at, hash) VALUES('tx', 't', 's', 1.0, 'h-tx')"
        )
        self.assertTrue(self.mem.conn.in_transaction)
        with self.assertRaises(auto_policy.PolicyError):
            auto_policy.update_policy(self.mem, max_per_day=9)
        self.assertTrue(self.mem.conn.in_transaction)
        self.assertEqual(
            auto_policy.evaluate(self.mem, "draft_tracking_reply", order_value="5.00", currency="USD")["reason"],
            "transaction_busy",
        )
        self.assertTrue(self.mem.conn.in_transaction)
        with self.assertRaises(auto_policy.PolicyError):
            auto_policy.undo(self.mem, k2["undo_token"])
        self.assertTrue(self.mem.conn.in_transaction)
        self.mem.conn.rollback()
        self.assertIsNone(
            self.mem.conn.execute("SELECT 1 FROM facts WHERE hash='h-tx'").fetchone()
        )

        # Legacy table without idempotency_key column + missing id=1 row recovers safely
        legacy = Memory(self.root / "legacy.db")
        self.addCleanup(legacy.close)
        legacy.conn.executescript(
            "CREATE TABLE auto_policy (id INTEGER PRIMARY KEY CHECK (id=1), enabled INTEGER NOT NULL DEFAULT 0,"
            " actions TEXT NOT NULL DEFAULT '[]', max_per_day INTEGER NOT NULL DEFAULT 5,"
            " max_order_value TEXT NOT NULL DEFAULT '100.00', currency TEXT NOT NULL DEFAULT 'USD',"
            " updated_at REAL NOT NULL DEFAULT 0);"
            "CREATE TABLE auto_policy_log (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL,"
            " action TEXT NOT NULL, reference TEXT NOT NULL DEFAULT '', order_value TEXT NOT NULL DEFAULT '0.00',"
            " currency TEXT NOT NULL DEFAULT 'USD', summary TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,"
            " undo_token TEXT UNIQUE NOT NULL, created_at REAL NOT NULL, undone_at REAL);"
        )
        migrated = auto_policy.update_policy(
            legacy, enabled=True, actions=["draft_tracking_reply"], max_per_day=2, max_order_value="20.00"
        )
        self.assertTrue(migrated["enabled"])
        cols = {row[1] for row in legacy.conn.execute("PRAGMA table_info(auto_policy_log)").fetchall()}
        self.assertIn("idempotency_key", cols)
        leg_ev = auto_policy.evaluate(
            legacy, "draft_tracking_reply", order_value="5.00", currency="USD",
            reference="LEG-1", idempotency_key="legacy-key-1", now=1800000300.0,
        )
        self.assertTrue(leg_ev["allowed"])
        leg_dup = auto_policy.evaluate(
            legacy, "draft_tracking_reply", order_value="5.00", currency="USD",
            reference="LEG-1", idempotency_key="legacy-key-1", now=1800000301.0,
        )
        self.assertTrue(leg_dup["duplicate"])
        self.assertEqual(leg_dup["log_id"], leg_ev["log_id"])


class OpsRisksAndWorkspaceFilesTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.ws_a = self.root / "ws_a"
        self.ws_b = self.root / "ws_b"
        self.ws_a.mkdir()
        self.ws_b.mkdir()
        self.mem_a = Memory(self.ws_a / "zeno.db")
        self.addCleanup(self.mem_a.close)
        self.mem_b = Memory(self.ws_b / "zeno.db")
        self.addCleanup(self.mem_b.close)

    def test_ops_risks_flags_overdue_pos_and_never_claims_all_clear_when_unavailable(self):
        from zeno.ops_risks import build_ops_risks

        now = datetime(2027, 1, 10, 9, 0, tzinfo=timezone.utc)
        _seed_po(self.mem_a, "PO-LATE", "Northwind", "SKU-1", "10", "5.00", due="2027-01-05", confirmed=True)
        _seed_po(self.mem_a, "PO-DRAFT", "Northwind", "SKU-2", "10", "5.00", due="2027-01-05", confirmed=False)
        _seed_po(self.mem_a, "PO-DONE", "Northwind", "SKU-3", "10", "5.00", due="2027-01-05", confirmed=True, received="10")

        broken_suite = MagicMock()
        broken_suite.receivables.side_effect = RuntimeError("db locked")

        res = build_ops_risks(self.mem_a, suite=broken_suite, now=now)
        self.assertEqual(res["status"], "partial")
        self.assertIn("invoices", res["unavailable"])
        self.assertEqual([i["record_id"] for i in res["items"]], ["PO-LATE"])
        self.assertEqual(res["items"][0]["kind"], "fact")

        # Empty workspace with unavailable source MUST NOT claim clear
        empty_partial = build_ops_risks(self.mem_b, suite=broken_suite, now=now)
        self.assertEqual(empty_partial["status"], "partial")
        self.assertNotIn("no urgent", empty_partial["summary"].lower())
        self.assertIn("unavailable", empty_partial["summary"].lower())

        clean = build_ops_risks(self.mem_b, suite=None, now=now)
        self.assertEqual(clean["status"], "ok")
        self.assertEqual(clean["items"], [])

        # Live dashboard mode (require_invoices=True) refuses "Clear" when suite is None
        req_inv = build_ops_risks(self.mem_b, suite=None, require_invoices=True, now=now)
        self.assertEqual(req_inv["status"], "partial")
        self.assertIn("invoices", req_inv["unavailable"])
        self.assertNotIn("no urgent", req_inv["summary"].lower())

        # Working suite.receivables() flags overdue invoice cleanly
        good_suite = MagicMock()
        good_suite.receivables.return_value = [{"id": 77, "due_date": "2027-01-02"}]
        inv_res = build_ops_risks(self.mem_b, suite=good_suite, require_invoices=True, now=now)
        self.assertEqual(inv_res["status"], "ok")
        self.assertEqual([i["record_id"] for i in inv_res["items"]], ["INV-77"])

        # 200 delivered confirmed POs + 1 open overdue PO MUST still surface the open overdue PO
        ws_c = self.root / "ws_c"
        ws_c.mkdir()
        mem_c = Memory(ws_c / "zeno.db")
        self.addCleanup(mem_c.close)
        for idx in range(200):
            _seed_po(mem_c, f"PO-DEL-{idx:03d}", "Northwind", "SKU-D", "1", "1.00", due="2020-01-01", confirmed=True, received="1")
        _seed_po(mem_c, "PO-OPEN-LATE", "Northwind", "SKU-O", "5", "2.00", due="2025-01-01", confirmed=True)
        unmasked = build_ops_risks(mem_c, suite=None, now=now)
        self.assertEqual(unmasked["status"], "ok")
        self.assertFalse(unmasked["truncated"])
        self.assertEqual([i["record_id"] for i in unmasked["items"]], ["PO-OPEN-LATE"])

        # >200 confirmed undelivered POs marks status="partial" and never emits "No urgent"
        for idx in range(205):
            _seed_po(self.mem_b, f"PO-FUT-{idx:03d}", "Northwind", "SKU-F", "1", "1.00", due="2030-01-01", confirmed=True)
        trunc = build_ops_risks(self.mem_b, suite=None, now=now)
        self.assertTrue(trunc["truncated"])
        self.assertEqual(trunc["status"], "partial")
        self.assertNotIn("no urgent", trunc["summary"].lower())

    def test_workspace_scoped_reminders_rules_stamps_and_globals(self):
        from zeno import automation, scheduler, workstation

        workstation.add_reminder("ws A reminder", 0, data_dir=self.ws_a)
        workstation.add_reminder("ws B reminder", 0, data_dir=self.ws_b)
        self.assertEqual([r["text"] for r in workstation.due_reminders(data_dir=self.ws_a)], ["ws A reminder"])
        self.assertEqual([r["text"] for r in workstation.due_reminders(data_dir=self.ws_b)], ["ws B reminder"])
        items_a = workstation.due_reminders(data_dir=self.ws_a)
        workstation.mark_reminders_done(items_a, data_dir=self.ws_a)
        self.assertEqual(workstation.due_reminders(data_dir=self.ws_a), [])
        self.assertEqual(len(workstation.due_reminders(data_dir=self.ws_b)), 1)

        automation.add_rule("price below 10 for widget", "notify me", data_dir=self.ws_a)
        self.assertEqual(len(automation.load_rules(data_dir=self.ws_a)), 1)
        self.assertEqual(automation.load_rules(data_dir=self.ws_b), [])

        # Consolidation stamp isolation via data_dir
        automation.consolidate_memory(self.mem_a, data_dir=self.ws_a)
        self.assertFalse(automation.consolidation_due(data_dir=self.ws_a))
        self.assertTrue(automation.consolidation_due(data_dir=self.ws_b))

        # Default data_dir=None still respects patched module globals
        patched_rem = self.root / "global_rem.json"
        patched_rules = self.root / "global_rules.json"
        with patch.object(workstation, "REMINDERS_FILE", patched_rem), \
             patch.object(automation, "RULES_FILE", patched_rules):
            workstation.add_reminder("global rem", 0)
            automation.add_rule("price below 5 for x", "ping")
            self.assertEqual([r["text"] for r in workstation.due_reminders()], ["global rem"])
            self.assertEqual(len(automation.load_rules()), 1)

        workstation.add_reminder("ws A due", 0, data_dir=self.ws_a)
        tick_a = scheduler.tick(self.mem_a, data_dir=self.ws_a)
        self.assertIn("ws A due", [r.get("reminder") for r in tick_a])
        self.assertNotIn("ws B reminder", [r.get("reminder") for r in tick_a])


class DashboardApisTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "zeno.db")
        self.addCleanup(self.mem.close)
        self.brain = MagicMock()
        self.brain.memory = self.mem
        self.brain.suite = None
        self.brain.paused = False

        from zeno import dashboard
        self.srv = dashboard.serve_async(self.brain, port=0)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        import re
        self.port = self.srv.server_port
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as resp:
            page = resp.read().decode("utf-8")
        self.token = re.search(r'name="zeno-token" content="([0-9a-f]+)"', page).group(1)

    def _req(self, path: str, body=None, *, token: str | None = None, host: str | None = None, origin: str | None = None):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        if token is not None:
            headers["X-Zeno-Token"] = token
        if host is not None:
            headers["Host"] = host
        if origin is not None:
            headers["Origin"] = origin
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_auth_and_endpoints_for_procedures_ops_risks_and_auto_policy(self):
        from zeno import procedures

        for path in ("/api/procedures", "/api/ops-risks", "/api/auto-policy"):
            code, _ = self._req(path)
            self.assertEqual(code, 401, path)
            code, _ = self._req(path, token=self.token, origin="https://evil.example")
            self.assertEqual(code, 403, path)
        for path in ("/api/procedures", "/api/auto-policy"):
            code, _ = self._req(path, {"action": "bad"})
            self.assertEqual(code, 401, path)
            code, _ = self._req(path, {"action": "bad"}, token=self.token, origin="https://evil.example")
            self.assertEqual(code, 403, path)

        # Seed one procedure in this workspace and one in another workspace
        ws = procedures.workspace(self.mem)
        with self.mem._lock, self.mem.conn as db:
            pid = db.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,2,'windows.buttons')",
                ("s1", ws, "abcdef123456", "rev1", "Prepare", "OldBtn",
                 json.dumps([["NewBtn", "Ready"]]), "", 77, 1800000000.0),
            ).lastrowid
            other_id = db.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,'windows.buttons')",
                ("s2", "other-ws", "111122223333", "rev2", "A", "B",
                 json.dumps([["C", "D"]]), "", 88, 1800000000.0),
            ).lastrowid

        code, listed = self._req("/api/procedures", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual([i["id"] for i in listed["items"]], [pid])
        self.assertEqual(listed["items"][0]["app_version"], "abcdef12")

        code, _ = self._req("/api/procedures", {"action": "disable", "id": other_id}, token=self.token)
        self.assertEqual(code, 404)
        code, _ = self._req("/api/procedures", {"action": "disable", "id": True}, token=self.token)
        self.assertEqual(code, 400)
        code, _ = self._req("/api/procedures", {"action": "disable", "id": 2**63}, token=self.token)
        self.assertEqual(code, 400)

        code, dis = self._req("/api/procedures", {"action": "disable", "id": pid}, token=self.token)
        self.assertEqual(code, 200)
        self.assertFalse(dis["items"][0]["enabled"])
        code, en = self._req("/api/procedures", {"action": "enable", "id": pid}, token=self.token)
        self.assertEqual(code, 200)
        self.assertTrue(en["items"][0]["enabled"])
        epoch_before = self.mem.conn.execute(
            "SELECT generation FROM procedure_epochs WHERE workspace=?", (ws,)
        ).fetchone()
        code, forgotten = self._req("/api/procedures", {"action": "forget", "id": pid}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(forgotten["items"], [])
        epoch_after = self.mem.conn.execute(
            "SELECT generation FROM procedure_epochs WHERE workspace=?", (ws,)
        ).fetchone()
        self.assertIsNotNone(epoch_after)
        self.assertNotEqual(epoch_before, epoch_after)

        _seed_po(self.mem, "PO-API", "Northwind", "SKU-1", "5", "10.00", due="2020-01-01", confirmed=True)
        code, risks = self._req("/api/ops-risks", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(risks["status"], "partial")  # brain.suite is None -> invoices unavailable
        self.assertIn("invoices", risks["unavailable"])
        self.assertEqual(risks["items"][0]["record_id"], "PO-API")

        code, _ = self._req(
            "/api/auto-policy", {"action": "save", "max_per_day": None}, token=self.token
        )
        self.assertEqual(code, 400)

        code, pol = self._req(
            "/api/auto-policy",
            {"action": "save", "enabled": True, "actions": ["draft_tracking_reply"], "max_per_day": 3, "max_order_value": "25.00", "currency": "USD"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertTrue(pol["enabled"])
        code, test_res = self._req(
            "/api/auto-policy",
            {"action": "test", "policy_action": "draft_tracking_reply", "order_value": "20.00", "currency": "USD"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertTrue(test_res["allowed"])
        self.assertEqual(test_res["today_used"], 0)


if __name__ == "__main__":
    unittest.main()
