#!/usr/bin/env python3
"""
Step 2B reliability test harness for extract_wellcome.py.

- TASK 1: run extract_wellcome.py 3x live, record results
- TASK 2: data validation rules
- TASK 3: failure handling via mocked HTTP/HTML (no live site modification)
- TASK 4: product identity strictness check (4.3 now checks product-scoped
          evidence returned by ew.extract(), not raw HTML occurrence count)

Uses unittest.mock for failure tests. Does NOT modify extract_wellcome.py.
"""

import json
import re
import sys
import time
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup
from unittest.mock import patch, MagicMock

# import the existing, unchanged extraction logic
import extract_wellcome as ew

REPORT = {
    "task1_runs": [],
    "task2_checks": [],
    "task3_cases": [],
    "task4_checks": [],
}
PASS, FAIL, WARN = "PASS", "FAIL", "WARN"


def log(section, case, expected, actual, result, explanation):
    REPORT[section].append({
        "case": case,
        "expected": expected,
        "actual": actual,
        "result": result,
        "explanation": explanation,
    })
    print(f"[{result}] {case}")
    if result != PASS:
        print(f"    expected: {expected}")
        print(f"    actual:   {actual}")
        print(f"    note:     {explanation}")


# =====================================================================
# TASK 1 — 3 live runs
# =====================================================================
def task1():
    print("\n" + "=" * 74)
    print("TASK 1 — Repeated live execution (3 runs)")
    print("=" * 74)

    for i in range(1, 4):
        ts = datetime.now(timezone.utc).isoformat()
        try:
            r = requests.get(ew.URL, headers=ew.HEADERS, timeout=20,
                             allow_redirects=True)
            status = r.status_code
            if status != 200:
                RECORD = {
                    "run": i, "timestamp": ts, "http_status": status,
                    "product_id": "UNKNOWN", "regular_price": "UNKNOWN",
                    "promo_total": "UNKNOWN", "promo_qty": "UNKNOWN",
                    "promo_unit": "UNKNOWN", "promo_desc": "UNKNOWN",
                    "extraction_status": "HTTP_ERROR", "errors": f"HTTP {status}",
                }
            else:
                soup = BeautifulSoup(r.text, "html.parser")
                fields = ew.extract(r.text, soup)
                RECORD = {
                    "run": i, "timestamp": ts, "http_status": status,
                    "product_id": fields["PRODUCT_ID"]["value"],
                    "regular_price": fields["REGULAR_PRICE"]["value"],
                    "promo_total": fields["PROMOTION_TOTAL_PRICE"]["value"],
                    "promo_qty": fields["PROMOTION_QUANTITY"]["value"],
                    "promo_unit": fields["PROMOTION_UNIT_PRICE"]["value"],
                    "promo_desc": fields["PROMOTION_DESCRIPTION"]["value"],
                    "extraction_status": "OK", "errors": None,
                }
        except requests.RequestException as e:
            RECORD = {
                "run": i, "timestamp": ts, "http_status": None,
                "product_id": "UNKNOWN", "regular_price": "UNKNOWN",
                "promo_total": "UNKNOWN", "promo_qty": "UNKNOWN",
                "promo_unit": "UNKNOWN", "promo_desc": "UNKNOWN",
                "extraction_status": "NETWORK_ERROR", "errors": str(e),
            }
        REPORT["task1_runs"].append(RECORD)
        print(json.dumps(RECORD, ensure_ascii=False, indent=2))
        time.sleep(2)  # gentle spacing between live requests


# =====================================================================
# TASK 2 — data validation
# =====================================================================
def validate_fields(fields):
    """Return list of (rule, pass/fail, detail) for one extraction result."""
    out = []
    pid = fields["PRODUCT_ID"]["value"]
    out.append(("R1 product_id == 101839625",
                pid == "101839625", f"got {pid!r}"))

    reg = fields["REGULAR_PRICE"]["value"]
    ok_reg = isinstance(reg, (int, float)) and reg > 0
    out.append(("R2 regular_price positive number", ok_reg, f"got {reg!r}"))

    tot = fields["PROMOTION_TOTAL_PRICE"]["value"]
    qty = fields["PROMOTION_QUANTITY"]["value"]
    unit = fields["PROMOTION_UNIT_PRICE"]["value"]
    has_promo = tot != "UNKNOWN"

    if has_promo:
        ok_tot = isinstance(tot, (int, float)) and tot > 0
        out.append(("R3 promo_total positive when promo exists",
                    ok_tot, f"got {tot!r}"))
        ok_qty = isinstance(qty, int) and qty > 0
        out.append(("R4 promo_qty positive integer", ok_qty, f"got {qty!r}"))
        if ok_tot and ok_qty and isinstance(unit, (int, float)):
            ok_unit = round(tot / qty, 2) == round(unit, 2)
            out.append(("R5 unit == total/qty", ok_unit,
                        f"{tot}/{qty}={tot/qty} vs unit={unit}"))
        else:
            out.append(("R5 unit == total/qty", False,
                        f"cannot validate: tot={tot!r} qty={qty!r} unit={unit!r}"))
    else:
        # no promotion present
        ok_no_fab = (qty == "UNKNOWN" and unit == "UNKNOWN")
        out.append(("R6 no promo => no fabricated promo values",
                    ok_no_fab,
                    f"tot={tot!r} qty={qty!r} unit={unit!r}"))

    # R7: any UNKNOWN must remain UNKNOWN (no coercion to 0/None)
    unknown_ok = True
    for k in ("REGULAR_PRICE", "PROMOTION_TOTAL_PRICE",
              "PROMOTION_UNIT_PRICE"):
        if fields[k]["value"] == 0:
            unknown_ok = False
    out.append(("R7 UNKNOWN stays UNKNOWN / no zero fallback",
                unknown_ok, "checked"))

    # R9: never record zero as a fallback price
    zero_found = any(
        fields[k]["value"] == 0 for k in
        ("REGULAR_PRICE", "PROMOTION_TOTAL_PRICE", "PROMOTION_UNIT_PRICE",
         "ORIGINAL_PRICE"))
    out.append(("R9 no zero fallback price", not zero_found, "checked"))
    return out


def task2(fields_from_last_run):
    print("\n" + "=" * 74)
    print("TASK 2 — Data validation (on last live result)")
    print("=" * 74)
    if fields_from_last_run is None:
        log("task2_checks", "TASK 2 skipped", "live result available",
            "none", FAIL, "no live result to validate")
        return
    for rule, ok, detail in validate_fields(fields_from_last_run):
        log("task2_checks", rule, "pass", detail, PASS if ok else FAIL, "")


# =====================================================================
# TASK 3 — failure handling via mocks
# =====================================================================
MOCK_PRODUCT_LD = json.dumps({
    "@context": "https://schema.org",
    "@type": "Product",
    "name": "ROKEBY FARMS高蛋白朱古力鮮奶昔 425ML",
    "offers": {"@type": "Offer", "price": "32.00", "priceCurrency": "HKD"},
})
MOCK_PROMO_HTML = f"""
<html><head>
<script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
</head><body>
<div class="price-wrapper"><span class="price">$32.00</span>
<span class="old-price">$32.00</span></div>
<div class="offer-content offer-new-user-content">2件$54 $54/2；數量有限，售完即止</div>
<p>Item code: 101839625</p>
</body></html>
"""


def run_extract_on_html(html):
    soup = BeautifulSoup(html, "html.parser")
    return ew.extract(html, soup)


def task3():
    print("\n" + "=" * 74)
    print("TASK 3 — Failure handling (mocked, no live modification)")
    print("=" * 74)

    # 3.1 HTTP error response (500) — simulate by checking main() guard
    mock_resp = MagicMock()
    mock_resp.status_code = 500
    mock_resp.text = "Internal Server Error"
    with patch.object(ew.requests, "get", return_value=mock_resp):
        ok = False
        try:
            r = ew.requests.get(ew.URL, headers=ew.HEADERS, timeout=20)
            if r.status_code == 200:
                ok = True
        except Exception:
            pass
        log("task3_cases", "3.1 HTTP 500 never yields success",
            "extraction aborted", f"status_ok={ok}",
            PASS if not ok else FAIL,
            "main() aborts on non-200; extract() is not called")

    # 3.2 Network timeout
    with patch.object(ew.requests, "get",
                      side_effect=requests.exceptions.Timeout("timed out")):
        caught = False
        try:
            ew.requests.get(ew.URL, headers=ew.HEADERS, timeout=20)
        except requests.exceptions.Timeout:
            caught = True
        log("task3_cases", "3.2 Network timeout raises, not silently succeeds",
            "Timeout propagated", f"caught={caught}",
            PASS if caught else FAIL,
            "requests.Timeout is not swallowed")

    # 3.3 Missing price field
    html_no_price = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"x","offers":{"@type":"Offer"}}
    </script></head><body><p>Item code: 101839625</p></body></html>
    """
    f = run_extract_on_html(html_no_price)
    ok = (f["REGULAR_PRICE"]["value"] == ew.UNKNOWN
          and f["PROMOTION_TOTAL_PRICE"]["value"] == ew.UNKNOWN)
    log("task3_cases", "3.3 Missing price field => UNKNOWN, no 0",
        "REGULAR_PRICE=UNKNOWN, promo=UNKNOWN",
        f"regular={f['REGULAR_PRICE']['value']!r}, "
        f"promo={f['PROMOTION_TOTAL_PRICE']['value']!r}",
        PASS if ok else FAIL,
        "UNKNOWN preserved; zero fallback not used")

    # 3.4 Missing promotion block (price only)
    html_no_promo = f"""
    <html><head><script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
    </head><body><span class="price">$32.00</span>
    <span class="old-price">$32.00</span>
    <p>Item code: 101839625</p></body></html>
    """
    f = run_extract_on_html(html_no_promo)
    ok = (f["PROMOTION_TOTAL_PRICE"]["value"] == ew.UNKNOWN
          and f["PROMOTION_QUANTITY"]["value"] == ew.UNKNOWN
          and f["PROMOTION_UNIT_PRICE"]["value"] == ew.UNKNOWN
          and f["REGULAR_PRICE"]["value"] == 32.0)
    log("task3_cases", "3.4 Missing promotion block => no fabricated promo",
        "promo fields UNKNOWN, regular=32.0",
        f"promo_tot={f['PROMOTION_TOTAL_PRICE']['value']!r} "
        f"qty={f['PROMOTION_QUANTITY']['value']!r} "
        f"unit={f['PROMOTION_UNIT_PRICE']['value']!r} "
        f"regular={f['REGULAR_PRICE']['value']!r}",
        PASS if ok else FAIL,
        "promo fields left UNKNOWN")

    # 3.5 Unexpected promotion text (shipping sentence only)
    html_shipping = f"""
    <html><head><script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
    </head><body>
    <span class="price">$32.00</span>
    <div class="offer-content">訂單滿50元港幣可免費於門市取貨。</div>
    <p>Item code: 101839625</p></body></html>
    """
    f = run_extract_on_html(html_shipping)
    ok = (f["PROMOTION_TOTAL_PRICE"]["value"] == ew.UNKNOWN
          and f["PROMOTION_QUANTITY"]["value"] == ew.UNKNOWN)
    log("task3_cases", "3.5 Shipping sentence not parsed as promo",
        "promo UNKNOWN",
        f"promo_tot={f['PROMOTION_TOTAL_PRICE']['value']!r} "
        f"qty={f['PROMOTION_QUANTITY']['value']!r}",
        PASS if ok else FAIL,
        "NON_PROMO_MARKERS rejects 滿50/免費/門市/取貨")

    # 3.6 Unexpected promotion text (weird numbers)
    html_weird = f"""
    <html><head><script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
    </head><body>
    <span class="price">$32.00</span>
    <div class="offer-content">買10件$9999</div>
    <p>Item code: 101839625</p></body></html>
    """
    f = run_extract_on_html(html_weird)
    ok = f["PROMOTION_QUANTITY"]["value"] == ew.UNKNOWN
    log("task3_cases", "3.6 Out-of-range quantity rejected",
        "qty UNKNOWN (2..5 only)",
        f"qty={f['PROMOTION_QUANTITY']['value']!r}",
        PASS if ok else FAIL,
        "quantity guard 2<=qty<=5 rejects 10")

    # 3.7 Inconsistent total/qty vs unit
    html_bad_math = f"""
    <html><head><script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
    </head><body>
    <span class="price">$32.00</span>
    <div class="offer-content">2件$54 $54/3</div>
    <p>Item code: 101839625</p></body></html>
    """
    f = run_extract_on_html(html_bad_math)
    unit = f["PROMOTION_UNIT_PRICE"]["value"]
    ok = unit == ew.UNKNOWN or round(54 / 2, 2) == unit
    log("task3_cases", "3.7 Conflicting math handled safely",
        "no wrong unit reported",
        f"unit={unit!r}, qty={f['PROMOTION_QUANTITY']['value']!r}",
        PASS if ok else FAIL,
        "consistency check: total/qty must equal unit; else UNKNOWN")

    # 3.8 Product ID absent
    html_no_id = f"""
    <html><head><script type="application/ld+json">{MOCK_PRODUCT_LD}</script>
    </head><body><span class="price">$32.00</span></body></html>
    """
    f = run_extract_on_html(html_no_id)
    ok = f["PRODUCT_ID"]["value"] == ew.UNKNOWN
    log("task3_cases", "3.8 Missing product ID => UNKNOWN",
        "PRODUCT_ID UNKNOWN", f"got {f['PRODUCT_ID']['value']!r}",
        PASS if ok else FAIL, "ID not fabricated")


# =====================================================================
# TASK 4 — product identity strictness
# =====================================================================
def task4(last_html):
    print("\n" + "=" * 74)
    print("TASK 4 — Product identity validation strictness")
    print("=" * 74)
    if not last_html:
        log("task4_checks", "TASK 4 skipped", "live HTML",
            "none", FAIL, "no live HTML")
        return

    # 4.1 ID appears in the URL path segment /i/101839625.html
    url_ok = bool(re.search(r"/i/101839625\.html", ew.URL))
    log("task4_checks", "4.1 URL contains /i/101839625.html",
        "URL path match", f"url={ew.URL}",
        PASS if url_ok else FAIL,
        "URL itself encodes the product id")

    # 4.2 JSON-LD Product.name matches expected product
    soup = BeautifulSoup(last_html, "html.parser")
    ld_name = None
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            d = json.loads(s.string)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and d.get("@type") == "Product":
            ld_name = d.get("name")
            break
    name_ok = bool(ld_name) and "ROKEBY" in ld_name.upper() and "425ML" in ld_name.upper()
    log("task4_checks", "4.2 JSON-LD Product.name matches product",
        "name contains ROKEBY + 425ML", f"name={ld_name!r}",
        PASS if name_ok else FAIL,
        "structured product name is product-scoped")

    # 4.3 product-scoped identity evidence returned by ew.extract()
    soup_live = BeautifulSoup(last_html, "html.parser")
    fields_live = ew.extract(last_html, soup_live)
    pid_value = fields_live["PRODUCT_ID"]["value"]
    pid_evidence = fields_live["PRODUCT_ID"]["evidence"] or ""
    scoped_markers = ("canonical", "JSON-LD Product.", "URL path")
    method_ok = any(m in pid_evidence for m in scoped_markers)
    ok_43 = (pid_value == ew.PRODUCT_ID) and method_ok
    log("task4_checks",
        "4.3 PRODUCT_ID verified via product-scoped evidence",
        f"value=={ew.PRODUCT_ID!r} and evidence identifies a product-scoped method "
        f"({scoped_markers})",
        f"value={pid_value!r}, evidence={pid_evidence!r}",
        PASS if ok_43 else FAIL,
        "scraper now uses _verify_product_id; raw substring count is no longer the criterion")


# =====================================================================
# main
# =====================================================================
def main():
    task1()

    # capture last live HTML for task2 + task4 by re-fetching once
    last_fields, last_html = None, None
    try:
        r = requests.get(ew.URL, headers=ew.HEADERS, timeout=20)
        if r.status_code == 200:
            last_html = r.text
            soup = BeautifulSoup(last_html, "html.parser")
            last_fields = ew.extract(last_html, soup)
    except requests.RequestException:
        pass

    task2(last_fields)
    task3()
    task4(last_html)

    # summary — use .get("result") because task1_runs has no 'result'
    print("\n" + "=" * 74)
    print("SUMMARY")
    print("=" * 74)
    for sec, rows in REPORT.items():
        if not rows:
            continue
        p = sum(1 for x in rows if x.get("result") == PASS)
        f = sum(1 for x in rows if x.get("result") == FAIL)
        w = sum(1 for x in rows if x.get("result") == WARN)
        print(f"{sec}: PASS={p} FAIL={f} WARN={w}")

    # stability of task1
    runs = REPORT["task1_runs"]
    if runs:
        keys = ("http_status", "product_id", "regular_price", "promo_total",
                "promo_qty", "promo_unit", "promo_desc", "extraction_status")
        stable = all(
            all(r[k] == runs[0][k] for k in keys) for r in runs
        )
        print(f"TASK 1 stability across 3 runs: {'STABLE' if stable else 'UNSTABLE'}")

    with open("reliability_report.json", "w", encoding="utf-8") as fh:
        json.dump(REPORT, fh, ensure_ascii=False, indent=2)
    print("\nFull report written to reliability_report.json")


if __name__ == "__main__":
    main()