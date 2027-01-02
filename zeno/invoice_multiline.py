"""Local multi-line & PDF supplier invoice parser and read-only PO comparator.

Uses only stdlib + already-installed ``pypdf``. Zero network access, zero LLM
calls, zero database writes. Refuses scanned/blank, encrypted, oversized, linked,
or out-of-directory PDFs honestly instead of fabricating numbers.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import io
import os
from pathlib import Path
import re
import stat as stat_mod
from typing import Any

from .operator_desk import money
from .private_text import mask_secrets
from .suppliers import _cost

MAX_PDF_BYTES = 2 * 1024 * 1024
MAX_PDF_PAGES = 10
MAX_LINE_ITEMS = 100
MAX_TEXT_CHARS = 100_000
MAX_PO_MATCH = 50

_REQUIRED_HEADERS = ("invoice", "supplier", "po", "currency")
_KNOWN_HEADERS = frozenset({
    "invoice", "supplier", "po", "currency", "tax", "shipping", "discount", "total",
})
_TWO_DEC = Decimal("0.01")


class InvoiceError(ValueError):
    """Raised when an invoice file or text cannot be safely parsed."""


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_TWO_DEC, rounding=ROUND_HALF_UP)


_US_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?", re.ASCII)
_ASCII_PLAIN = re.compile(r"\d{1,12}(?:\.\d{1,2})?", re.ASCII)


def _money_strict(raw: str, label: str, *, allow_zero: bool = True) -> Decimal:
    cleaned = str(raw or "").strip()
    if "," in cleaned:
        if not _US_GROUPED.fullmatch(cleaned):
            raise InvoiceError(
                f"Invalid {label} amount (use '.' for decimals and standard comma grouping)."
            )
        cleaned = cleaned.replace(",", "")
    elif not _ASCII_PLAIN.fullmatch(cleaned):
        raise InvoiceError(f"Invalid {label} amount.")
    try:
        val = money(cleaned)
    except ValueError as exc:
        raise InvoiceError(f"Invalid {label} amount.") from exc
    if not allow_zero and val <= 0:
        raise InvoiceError(f"{label} must be positive.")
    return val


def _check_no_link_or_junction(raw_path: Path) -> None:
    if "\x00" in str(raw_path):
        raise InvoiceError("Invalid PDF path.")
    s = str(raw_path)
    drive, _ = os.path.splitdrive(s)
    if s.startswith(("\\\\", "//")) or drive.startswith(("\\\\", "//")):
        raise InvoiceError("Network/UNC PDF paths are not allowed.")
    # Check leaf and every parent component (including CWD ancestors for relative paths)
    # before resolve() so symlinks or Windows junctions are never silently followed.
    probe = raw_path if raw_path.is_absolute() else raw_path.absolute()
    checked: set[str] = set()
    while True:
        key = str(probe)
        if key in checked:
            break
        checked.add(key)
        if os.path.islink(probe) or (hasattr(probe, "is_junction") and probe.is_junction()):
            raise InvoiceError("Linked or junctioned PDF paths are not allowed.")
        parent = probe.parent
        if parent == probe:
            break
        probe = parent


def extract_pdf_text(path: Path | str, *, base_dir: Path | None = None) -> str:
    """Safely extract bounded plain text from a local, unencrypted PDF."""
    if not isinstance(path, (str, Path)):
        raise InvoiceError("Invalid PDF path.")
    if "\x00" in str(path):
        raise InvoiceError("Invalid PDF path.")
    raw_path = Path(path)
    _check_no_link_or_junction(raw_path)
    resolved = raw_path.resolve()
    if base_dir is not None:
        base_resolved = Path(base_dir).resolve()
        if not resolved.is_relative_to(base_resolved):
            raise InvoiceError("PDF path is outside the allowed directory.")
    if resolved.suffix.lower() != ".pdf":
        raise InvoiceError("Expected a .pdf file.")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(resolved, flags)
    except OSError as exc:
        raise InvoiceError("PDF file could not be accessed.") from exc
    try:
        st = os.fstat(fd)
        if not stat_mod.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise InvoiceError("Use a regular, unlinked PDF file.")
        if st.st_size <= 0 or st.st_size > MAX_PDF_BYTES:
            raise InvoiceError("PDF size must be between 1 byte and 2 MiB.")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(MAX_PDF_BYTES + 1)
    finally:
        os.close(fd)
    return extract_bytes(data)


def extract_bytes(data: bytes) -> str:
    """Use the same parser for a dashboard file without writing it to disk."""
    if len(data) > MAX_PDF_BYTES:
        raise InvoiceError("PDF exceeds the 2 MiB local limit.")
    if not data.startswith(b"%PDF-"):
        raise InvoiceError("File header is not a valid PDF document.")

    try:
        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
    except Exception as exc:
        raise InvoiceError("PDF could not be parsed locally.") from exc

    if reader.is_encrypted:
        raise InvoiceError("PDF is encrypted and cannot be read locally.")
    page_count = len(reader.pages)
    if page_count == 0:
        raise InvoiceError("PDF contains no pages.")
    if page_count > MAX_PDF_PAGES:
        raise InvoiceError(f"PDF exceeds the {MAX_PDF_PAGES}-page local extraction limit.")

    chunks: list[str] = []
    total_chars = 0
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception as exc:
            raise InvoiceError("PDF text extraction failed on a page.") from exc
        total_chars += len(page_text)
        if total_chars > MAX_TEXT_CHARS:
            raise InvoiceError("PDF text exceeds the local safety limit.")
        chunks.append(page_text)

    text = "\n".join(chunks).strip()
    if len(text) < 10:
        raise InvoiceError(
            "No extractable text found (likely a scanned PDF). Enter text manually or run OCR separately."
        )
    if mask_secrets(text) != text:
        raise InvoiceError("Remove private credentials from the PDF text before comparing.")
    return text


def parse_invoice_text(text: str) -> dict[str, Any]:
    """Parse structured multi-line invoice text and verify arithmetic."""
    if not isinstance(text, str):
        raise InvoiceError("Invoice text must be a string.")
    if len(text) > MAX_TEXT_CHARS:
        raise InvoiceError("Invoice text exceeds the local safety limit.")
    if mask_secrets(text) != text:
        raise InvoiceError("Remove private credentials from invoice text.")

    headers: dict[str, str] = {}
    items: list[dict[str, str]] = []
    seen_skus: set[str] = set()
    issues: list[str] = []

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if ":" not in line:
            raise InvoiceError(f"Unrecognized invoice line: {line[:60]}")
        key, value = (part.strip() for part in line.split(":", 1))
        key_low = key.lower()
        if key_low == "item":
            parts = [p.strip() for p in value.split("|")]
            if len(parts) not in (3, 4):
                raise InvoiceError("Item lines must be 'Item: SKU | qty | unit_price [| line_total]'.")
            sku, raw_qty, raw_price = parts[:3]
            if not sku or len(sku) > 120:
                raise InvoiceError("Each item must have a valid SKU (1–120 chars).")
            sku_key = sku.casefold()
            if sku_key in seen_skus:
                raise InvoiceError(f"Duplicate SKU '{sku}' in invoice.")
            seen_skus.add(sku_key)
            if len(items) >= MAX_LINE_ITEMS:
                raise InvoiceError(f"Invoice exceeds {MAX_LINE_ITEMS} line items.")
            qty = _money_strict(raw_qty, f"quantity for {sku}", allow_zero=False)
            price = _money_strict(raw_price, f"unit price for {sku}", allow_zero=False)
            expected_line = _cost(qty, price)
            declared_line = expected_line
            if len(parts) == 4:
                if not parts[3]:
                    raise InvoiceError(f"Empty line total field for {sku}.")
                declared_line = _money_strict(parts[3], f"line total for {sku}")
                if declared_line != expected_line:
                    issues.append(
                        f"Line total mismatch for {sku}: declared {declared_line:.2f} vs computed {expected_line:.2f}."
                    )
            items.append({
                "sku": sku,
                "qty": str(qty),
                "unit_price": f"{price:.2f}",
                "line_total": f"{expected_line:.2f}",
                "declared_line_total": f"{declared_line:.2f}",
            })
            continue
        if key_low not in _KNOWN_HEADERS:
            raise InvoiceError(f"Unknown invoice field '{key}'.")
        if key_low in headers:
            raise InvoiceError(f"Duplicate '{key}' header in invoice.")
        if not value:
            raise InvoiceError(f"Header '{key}' cannot be empty.")
        headers[key_low] = value

    missing = [field for field in _REQUIRED_HEADERS if field not in headers]
    if missing:
        raise InvoiceError("Missing required invoice field(s): " + ", ".join(missing) + ".")
    if not items:
        raise InvoiceError("Invoice must include at least one Item line.")

    currency = headers["currency"].upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise InvoiceError("Currency must be a three-letter ISO code.")
    raw_codes = [c.strip().upper() for c in re.split(r"[,;\s]+", headers["po"]) if c.strip()]
    po_codes = list(dict.fromkeys(raw_codes))
    if not po_codes or len(po_codes) > MAX_PO_MATCH:
        raise InvoiceError("Provide between 1 and 50 PO references.")

    tax = _money_strict(headers["tax"], "tax") if "tax" in headers else Decimal("0.00")
    shipping = _money_strict(headers["shipping"], "shipping") if "shipping" in headers else Decimal("0.00")
    discount = _money_strict(headers["discount"], "discount") if "discount" in headers else Decimal("0.00")

    subtotal = sum((Decimal(item["line_total"]) for item in items), Decimal("0.00"))
    if discount > subtotal + tax + shipping:
        raise InvoiceError("Discount exceeds invoice charges.")
    computed_total = _q2(subtotal + tax + shipping - discount)
    declared_total = (
        _money_strict(headers["total"], "total") if "total" in headers else computed_total
    )
    if "total" in headers and declared_total != computed_total:
        issues.append(
            f"Total mismatch: declared {currency} {declared_total:.2f} vs computed {currency} {computed_total:.2f}."
        )

    return {
        "invoice": headers["invoice"][:64],
        "supplier": headers["supplier"][:120],
        "po_codes": po_codes,
        "currency": currency,
        "items": items,
        "subtotal": f"{subtotal:.2f}",
        "tax": f"{tax:.2f}",
        "shipping": f"{shipping:.2f}",
        "discount": f"{discount:.2f}",
        "computed_total": f"{computed_total:.2f}",
        "declared_total": f"{declared_total:.2f}",
        "issues": issues,
    }


def compare_with_orders(
    memory,
    invoice: dict[str, Any],
    *,
    po_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Compare a parsed multi-line invoice read-only against local supplier_orders."""
    source_codes = invoice.get("po_codes") or [] if po_codes is None else po_codes
    codes = list(dict.fromkeys(str(c).strip().upper() for c in source_codes if str(c).strip()))
    if not codes or len(codes) > MAX_PO_MATCH:
        raise InvoiceError("Provide between 1 and 50 PO references to compare.")

    issues = list(invoice.get("issues") or [])
    matched_orders: list[dict[str, Any]] = []
    seen_order_ids: set[int] = set()
    missing_pos: list[str] = []

    with memory._lock:
        for code in codes:
            row = memory.conn.execute(
                "SELECT * FROM supplier_orders WHERE UPPER(code)=?",
                (code,),
            ).fetchone()
            if row is None and code.isascii() and code.isdecimal() and len(code) <= 18:
                oid_num = int(code)
                if 0 < oid_num < 2**63:
                    row = memory.conn.execute(
                        "SELECT * FROM supplier_orders WHERE id=?",
                        (oid_num,),
                    ).fetchone()
            if row is None:
                missing_pos.append(code)
            elif int(row["id"]) not in seen_order_ids:
                order = dict(row)
                seen_order_ids.add(int(order["id"]))
                confirmed = memory.conn.execute(
                    "SELECT 1 FROM supplier_records WHERE order_id=? AND kind='confirm' LIMIT 1",
                    (order["id"],),
                ).fetchone() is not None
                order["confirmed"] = confirmed
                matched_orders.append(order)

    for code in missing_pos:
        issues.append(f"PO {code} was not found in local supplier orders.")

    inv_supplier = str(invoice["supplier"]).strip().casefold()
    inv_ccy = str(invoice["currency"]).upper()
    expected_by_sku: dict[str, dict[str, Any]] = {}
    currency_mismatch = False

    for order in matched_orders:
        if not order["confirmed"]:
            issues.append(f"PO {order['code']} is still a draft (placement unconfirmed).")
        if order["supplier"].strip().casefold() != inv_supplier:
            issues.append(
                f"Supplier mismatch on PO {order['code']}: expected '{order['supplier']}', got '{invoice['supplier']}'."
            )
        if order["currency"].upper() != inv_ccy:
            currency_mismatch = True
            issues.append(
                f"Currency mismatch on PO {order['code']}: order is {order['currency'].upper()}, invoice is {inv_ccy}. No conversion performed."
            )
            continue
        sku_key = order["sku"].strip().casefold()
        qty = Decimal(order["qty"])
        price = Decimal(order["unit_cost"]).quantize(_TWO_DEC, rounding=ROUND_HALF_UP)
        if sku_key in expected_by_sku:
            entry = expected_by_sku[sku_key]
            entry["qty"] += qty
            if entry["unit_price"] != price:
                issues.append(f"Conflicting unit prices for {order['sku']} across matched POs.")
        else:
            expected_by_sku[sku_key] = {"sku": order["sku"], "qty": qty, "unit_price": price}

    inv_by_sku = {item["sku"].strip().casefold(): item for item in invoice["items"]}
    if not currency_mismatch:
        for sku_key, item in inv_by_sku.items():
            exp = expected_by_sku.get(sku_key)
            if exp is None:
                issues.append(f"Unexpected SKU {item['sku']} on invoice (not in matched POs).")
                continue
            inv_qty = Decimal(item["qty"])
            inv_price = Decimal(item["unit_price"])
            if inv_qty != exp["qty"]:
                issues.append(
                    f"Qty discrepancy for {item['sku']}: invoiced {inv_qty} vs ordered {exp['qty']}."
                )
            if inv_price != exp["unit_price"]:
                issues.append(
                    f"Price discrepancy for {item['sku']}: invoiced {inv_ccy} {inv_price:.2f} vs ordered {inv_ccy} {exp['unit_price']:.2f}."
                )
        for sku_key, exp in expected_by_sku.items():
            if sku_key not in inv_by_sku:
                issues.append(f"SKU {exp['sku']} from matched POs is missing on the invoice.")

    status = "discrepancy" if issues else "matched"
    summary = (
        f"Invoice {invoice['invoice']} matched {len(matched_orders)} PO(s) ({inv_ccy} {invoice['computed_total']})."
        if status == "matched"
        else f"Invoice {invoice['invoice']} has {len(issues)} discrepancy/issue(s) across {len(matched_orders)} matched PO(s)."
    )
    return {
        "status": status,
        "invoice": invoice,
        "orders": [
            {
                "id": o["id"],
                "code": o["code"],
                "supplier": o["supplier"],
                "sku": o["sku"],
                "qty": o["qty"],
                "unit_cost": o["unit_cost"],
                "currency": o["currency"],
                "confirmed": o["confirmed"],
            }
            for o in matched_orders
        ],
        "issues": issues,
        "summary": summary,
    }


def compare_attachment(memory, attachments):
    from .actions import ActionResult
    try:
        if len(attachments)!=1 or not attachments[0]["name"].lower().endswith(".txt"):
            raise InvoiceError("Attach one structured invoice as a TXT file. For PDF, use Inbox.")
        report=compare_with_orders(memory,parse_invoice_text(attachments[0]["text"]))
        message="\n".join([report["summary"], *report["issues"]])
        result=ActionResult(message,"done")
        result.spoken=report["summary"]
    except InvoiceError as error:
        result=ActionResult(str(error),"clarify")
        result.spoken="I couldn't compare that invoice. Check the format in Inbox."
    result.private_result=True
    return result


def compare_pdf_invoice(
    memory,
    path: Path | str,
    *,
    base_dir: Path | None = None,
    po_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Extract text from a safe local PDF invoice and compare against local POs."""
    text = extract_pdf_text(path, base_dir=base_dir)
    parsed = parse_invoice_text(text)
    return compare_with_orders(memory, parsed, po_codes=po_codes)
