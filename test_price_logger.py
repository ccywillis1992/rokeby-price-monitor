#!/usr/bin/env python3
"""
Tests for price_logger.py using temporary files (no live website).
"""

import csv
import os
import tempfile

import extract_wellcome as ew
import price_logger as pl

PASS, FAIL = "PASS", "FAIL"
results = []


def check(name, condition, detail=""):
    result = PASS if condition else FAIL
    results.append((name, result, detail))
    print(f"[{result}] {name}" + (f" — {detail}" if detail else ""))


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sample_fields():
    return {
        "PRODUCT_ID": {"value": "101839625"},
        "REGULAR_PRICE": {"value": 32.0},
        "ORIGINAL_PRICE": {"value": 32.0},
        "PROMOTION_TOTAL_PRICE": {"value": 54.0},
        "PROMOTION_QUANTITY": {"value": 2},
        "PROMOTION_UNIT_PRICE": {"value": 27.0},
        "PROMOTION_DESCRIPTION": {"value": "2件$54 $54/2；數量有限，售完即止"},
        "PROMOTION_VALIDITY": {"value": ew.UNKNOWN},
        "AVAILABILITY": {"value": ew.UNKNOWN},
    }


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "price_history.csv")

        # 1. CSV file creation and header
        pl._ensure_header(path)
        with open(path, newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh))
        check("1 CSV creation + header",
              os.path.exists(path) and header == pl.CSV_COLUMNS,
              f"header={header}")

        # 2. Successful record append
        pl.log_success(sample_fields(), path=path)
        rows = read_rows(path)
        check("2 successful append",
              len(rows) == 1 and rows[0]["extraction_status"] == "OK"
              and rows[0]["regular_price"] == "32.0",
              f"row={rows[0] if rows else None}")

        # 3. Two consecutive records retained
        pl.log_success(sample_fields(), path=path)
        rows = read_rows(path)
        check("3 two consecutive records retained",
              len(rows) == 2,
              f"count={len(rows)}")

        # 4. UNKNOWN fields remain literal UNKNOWN
        rows = read_rows(path)
        check("4 UNKNOWN preserved",
              rows[0]["promotion_validity"] == "UNKNOWN"
              and rows[0]["availability"] == "UNKNOWN",
              f"validity={rows[0]['promotion_validity']!r} "
              f"availability={rows[0]['availability']!r}")

        # 5. Chinese promotion description preserved
        rows = read_rows(path)
        check("5 Chinese description preserved",
              rows[0]["promotion_description"] == "2件$54 $54/2；數量有限，售完即止",
              f"got={rows[0]['promotion_description']!r}")

        # 6. Failed extraction writes ERROR + error_message
        pl.log_failure("HTTP 500", path=path)
        rows = read_rows(path)
        last = rows[-1]
        check("6 failure writes ERROR + message",
              last["extraction_status"] == "ERROR"
              and last["error_message"] == "HTTP 500",
              f"status={last['extraction_status']!r} "
              f"msg={last['error_message']!r}")

        # 7. Failed extraction never creates a zero price fallback
        check("7 failure has no zero price fallback",
              last["regular_price"] == "UNKNOWN"
              and last["promotion_total_price"] == "UNKNOWN"
              and last["promotion_unit_price"] == "UNKNOWN",
              f"regular={last['regular_price']!r} "
              f"promo_total={last['promotion_total_price']!r} "
              f"promo_unit={last['promotion_unit_price']!r}")

        # 8. Existing historical rows are not overwritten
        # record count should be 3 (2 success + 1 failure) and first row unchanged
        check("8 history not overwritten",
              len(rows) == 3
              and rows[0]["regular_price"] == "32.0"
              and rows[0]["promotion_description"] == "2件$54 $54/2；數量有限，售完即止",
              f"count={len(rows)}")

    print("\n" + "=" * 50)
    p = sum(1 for _, r, _ in results if r == PASS)
    f = sum(1 for _, r, _ in results if r == FAIL)
    print(f"TESTS: PASS={p} FAIL={f}")
    return 0 if f == 0 else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())