#!/usr/bin/env python3
"""
CSV price history logger for extract_wellcome.py.

- Appends one record per execution to price_history.csv
- Creates the file + header if missing
- Never overwrites existing rows
- Stores UNKNOWN as literal string "UNKNOWN"
- On extraction failure writes extraction_status=ERROR + error_message,
  and does NOT fabricate prices or product/promo data
"""

import csv
import os
from datetime import datetime, timezone

import extract_wellcome as ew

CSV_PATH = "price_history.csv"

CSV_COLUMNS = [
    "timestamp",
    "product_id",
    "regular_price",
    "original_price",
    "promotion_total_price",
    "promotion_quantity",
    "promotion_unit_price",
    "promotion_description",
    "promotion_validity",
    "availability",
    "extraction_status",
    "error_message",
]


def _ensure_header(path):
    """Create the CSV with header if it does not exist. Never overwrites."""
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            writer.writeheader()


def append_record(fields, extraction_status, error_message, path=CSV_PATH):
    """
    Append one row to the CSV.

    fields: dict as returned by extract_wellcome.extract() with keys
            PRODUCT_ID, REGULAR_PRICE, ORIGINAL_PRICE,
            PROMOTION_TOTAL_PRICE, PROMOTION_QUANTITY,
            PROMOTION_UNIT_PRICE, PROMOTION_DESCRIPTION,
            PROMOTION_VALIDITY, AVAILABILITY
            Each value is {"value": ..., "evidence": ...} or None.
    extraction_status: "OK" or "ERROR"
    error_message: string or ""
    """
    _ensure_header(path)

    def val(key):
        if not fields or key not in fields:
            return ew.UNKNOWN
        v = fields[key].get("value") if isinstance(fields[key], dict) else fields[key]
        return ew.UNKNOWN if v is None else v

    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "product_id": val("PRODUCT_ID"),
        "regular_price": val("REGULAR_PRICE"),
        "original_price": val("ORIGINAL_PRICE"),
        "promotion_total_price": val("PROMOTION_TOTAL_PRICE"),
        "promotion_quantity": val("PROMOTION_QUANTITY"),
        "promotion_unit_price": val("PROMOTION_UNIT_PRICE"),
        "promotion_description": val("PROMOTION_DESCRIPTION"),
        "promotion_validity": val("PROMOTION_VALIDITY"),
        "availability": val("AVAILABILITY"),
        "extraction_status": extraction_status,
        "error_message": error_message or "",
    }

    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writerow(row)

    return row


def log_success(fields, path=CSV_PATH):
    """Append a successful extraction record."""
    return append_record(fields, "OK", "", path=path)


def log_failure(error_message, path=CSV_PATH):
    """
    Append an error record. No fabricated prices or product data;
    all extracted fields are UNKNOWN.
    """
    empty_fields = {
        "PRODUCT_ID": {"value": ew.UNKNOWN},
        "REGULAR_PRICE": {"value": ew.UNKNOWN},
        "ORIGINAL_PRICE": {"value": ew.UNKNOWN},
        "PROMOTION_TOTAL_PRICE": {"value": ew.UNKNOWN},
        "PROMOTION_QUANTITY": {"value": ew.UNKNOWN},
        "PROMOTION_UNIT_PRICE": {"value": ew.UNKNOWN},
        "PROMOTION_DESCRIPTION": {"value": ew.UNKNOWN},
        "PROMOTION_VALIDITY": {"value": ew.UNKNOWN},
        "AVAILABILITY": {"value": ew.UNKNOWN},
    }
    return append_record(empty_fields, "ERROR", str(error_message), path=path)


def run_once(path=CSV_PATH):
    """
    Perform one extraction + one CSV append.
    Returns (status, row_or_None, error_or_None).
    On any failure, writes an ERROR row with no fabricated prices.
    """
    try:
        import requests
        from bs4 import BeautifulSoup

        r = requests.get(ew.URL, headers=ew.HEADERS, timeout=20, allow_redirects=True)
        if r.status_code != 200:
            err = f"HTTP {r.status_code}"
            row = log_failure(err, path=path)
            return "ERROR", row, err

        soup = BeautifulSoup(r.text, "html.parser")
        fields = ew.extract(r.text, soup)
        row = log_success(fields, path=path)
        return "OK", row, None
    except Exception as e:
        row = log_failure(str(e), path=path)
        return "ERROR", row, str(e)


if __name__ == "__main__":
    status, row, err = run_once()
    print(f"status={status}")
    if err:
        print(f"error={err}")
    if row:
        for k in CSV_COLUMNS:
            print(f"{k}={row[k]}")