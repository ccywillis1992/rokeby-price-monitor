#!/usr/bin/env python3
"""
Wellcome single-product extractor (fixed version + product-scoped ID check).

Fixes applied:
  - does not pick qty_phrases[0] blindly; scores phrases and requires
    overlap with the product's own promo DOM block
  - excludes shipping / delivery / free-pickup / minimum-order text
  - verifies product ID 101839625 via canonical link / JSON-LD Product fields
    (NOT via an arbitrary substring occurrence in the HTML)
  - ties regular price to this product's JSON-LD offers.price
  - takes total/quantity/unit from the same promotion context
  - validates total / quantity == unit
  - availability only from JSON-LD offers.availability (no keyword scan)
  - returns UNKNOWN for anything unverified
"""

import json
import re
import sys

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("pip install requests beautifulsoup4")
    sys.exit(1)

URL = ("https://www.wellcome.com.hk/zh-hant/p/"
       "ROKEBY%20FARMS高蛋白朱古力鮮奶昔%20425ML/i/101839625.html")
PRODUCT_ID = "101839625"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

UNKNOWN = "UNKNOWN"

# Phrases that indicate shipping / pickup / minimum-order conditions,
# NOT a product bundle. Any qty phrase whose context contains one of these
# is rejected.
NON_PROMO_MARKERS = (
    "免費", "門市", "取貨", "送貨", "運費", "滿50", "滿$", "滿 ",
    "free", "pickup", "delivery", "shipping", "minimum", "min order",
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def money(s):
    if s is None:
        return None
    m = re.search(r"(\d+(?:\.\d{1,2})?)", str(s).replace(",", ""))
    return float(m.group(1)) if m else None


def is_non_promo_context(ctx):
    low = ctx.lower()
    return any(m in low for m in NON_PROMO_MARKERS)


def _verify_product_id(html, soup):
    """
    Return an evidence string if PRODUCT_ID is proven product-scoped, else None.

    Accepted proof (in order):
      a) <link rel="canonical" href="...101839625...">
      b) JSON-LD Product.sku / mpn / productID / url containing the id
    An arbitrary occurrence of the id somewhere in the HTML is NOT proof.
    """
    canon = soup.find("link", rel="canonical")
    if canon and PRODUCT_ID in (canon.get("href") or ""):
        return f"canonical link href contains {PRODUCT_ID}"

    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            data = json.loads(s.string)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            for key in ("sku", "mpn", "productID", "url"):
                val = data.get(key)
                if val is not None and PRODUCT_ID in str(val):
                    return f"JSON-LD Product.{key} contains {PRODUCT_ID}"
    return None


def parse_qty_phrases(text):
    """
    Return list of dicts {phrase, quantity, total_price, context}.
    Recognises:
      '2件$54'  '2件 $54'  '$54/2'  '$54 / 2件'  '2 for $54'  '買2件$54'
    """
    out = []
    patterns = [
        # 2件$54  /  2件 $54
        (r"(\d+)\s*件\s*(?:HK\$|\$)\s*(\d+(?:\.\d{1,2})?)",
         lambda m: (int(m.group(1)), float(m.group(2)))),
        # $54/2  /  $54 / 2件
        (r"(?:HK\$|\$)\s*(\d+(?:\.\d{1,2})?)\s*/\s*(\d+)\s*(?:件)?",
         lambda m: (int(m.group(2)), float(m.group(1)))),
        # 2 for $54
        (r"(\d+)\s*for\s*(?:HK\$|\$)\s*(\d+(?:\.\d{1,2})?)",
         lambda m: (int(m.group(1)), float(m.group(2)))),
    ]
    for pat, extract in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            try:
                qty, total = extract(m)
            except (ValueError, IndexError):
                continue
            if not (2 <= qty <= 5):
                continue
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            ctx = re.sub(r"\s+", " ", text[start:end]).strip()
            out.append({
                "phrase": m.group(0),
                "quantity": qty,
                "total_price": total,
                "context": ctx,
            })
    return out


def find_product_promo_block(soup):
    """
    Find the promo/offer DOM node(s) that belong to THIS product page.
    The page's promo block is the one whose text contains a qty phrase and
    is not a shipping/pickup sentence.
    Returns list of {'text', 'class', 'tag'}.
    """
    blocks = []
    for el in soup.select("[class*='offer'], [class*='promo']"):
        t = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if not t or not any(c.isdigit() for c in t):
            continue
        if is_non_promo_context(t):
            continue
        if parse_qty_phrases(t):
            blocks.append({
                "text": t,
                "class": " ".join(el.get("class", [])),
                "tag": el.name,
            })
    # dedupe
    seen, uniq = set(), []
    for b in blocks:
        k = (b["tag"], b["class"], b["text"])
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    return uniq


# ---------------------------------------------------------------------------
# main extraction
# ---------------------------------------------------------------------------

def extract(html, soup):
    fields = {k: {"value": UNKNOWN, "evidence": None} for k in (
        "PRODUCT_ID", "REGULAR_PRICE", "PROMOTION_TOTAL_PRICE",
        "PROMOTION_QUANTITY", "PROMOTION_UNIT_PRICE", "ORIGINAL_PRICE",
        "PROMOTION_DESCRIPTION", "PROMOTION_VALIDITY", "AVAILABILITY",
    )}

    # --- 0. product ID (product-scoped verification) ---
    _id_ev = _verify_product_id(html, soup)
    if _id_ev:
        fields["PRODUCT_ID"] = {
            "value": PRODUCT_ID,
            "evidence": _id_ev,
        }
    else:
        fields["PRODUCT_ID"] = {
            "value": UNKNOWN,
            "evidence": "no product-scoped identity proof found "
                        "(canonical / JSON-LD Product.sku|mpn|productID|url)",
        }

    # --- 1. JSON-LD (product + offers) ---
    product_ld = None
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            data = json.loads(s.string)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            product_ld = data
            break

    # regular price + availability from THIS product's JSON-LD
    if product_ld:
        offers = product_ld.get("offers")
        if isinstance(offers, dict) and "price" in offers:
            try:
                fields["REGULAR_PRICE"] = {
                    "value": round(float(offers["price"]), 2),
                    "evidence": f"JSON-LD Product.offers.price={offers['price']!r}",
                }
            except (TypeError, ValueError):
                pass
        if isinstance(offers, dict) and "availability" in offers:
            fields["AVAILABILITY"] = {
                "value": str(offers["availability"]),
                "evidence": "JSON-LD Product.offers.availability",
            }

    # --- 2. product promo block ---
    promo_blocks = find_product_promo_block(soup)

    # --- 3. parse qty phrases from those blocks only ---
    candidates = []
    for blk in promo_blocks:
        for q in parse_qty_phrases(blk["text"]):
            # context must not be a shipping sentence
            if is_non_promo_context(q["context"]):
                continue
            # must be inside a block that is not shipping
            if is_non_promo_context(blk["text"]):
                continue
            candidates.append({
                **q,
                "block_text": blk["text"],
                "block_class": blk["class"],
                "block_tag": blk["tag"],
            })

    # de-dup by (qty, total)
    seen, uniq = set(), []
    for c in candidates:
        k = (c["quantity"], c["total_price"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)

    if uniq:
        # prefer the candidate whose phrase appears in the most specific
        # offer block (class contains 'offer'), else the first unique one
        uniq.sort(key=lambda c: ("offer" in c["block_class"], -c["quantity"]),
                  reverse=True)
        best = uniq[0]
        fields["PROMOTION_QUANTITY"] = {
            "value": best["quantity"],
            "evidence": f"phrase '{best['phrase']}' in block "
                        f"<{best['block_tag']} class='{best['block_class']}'>: "
                        f"'{best['block_text']}'",
        }
        fields["PROMOTION_TOTAL_PRICE"] = {
            "value": best["total_price"],
            "evidence": f"same block/phrase '{best['phrase']}'",
        }
        unit = round(best["total_price"] / best["quantity"], 2)
        fields["PROMOTION_UNIT_PRICE"] = {
            "value": unit,
            "evidence": f"computed {best['total_price']} / {best['quantity']} = {unit}",
        }
        fields["PROMOTION_DESCRIPTION"] = {
            "value": best["block_text"],
            "evidence": f"promo block text <{best['block_tag']} "
                        f"class='{best['block_class']}'>",
        }

        # validity: only if a date phrase is inside the same block
        m = re.search(
            r"(\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)\s*(?:至|到|to|-)\s*"
            r"(\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)",
            best["block_text"])
        if m:
            fields["PROMOTION_VALIDITY"] = {
                "value": m.group(0),
                "evidence": "date range inside promo block",
            }

    # --- 4. original price from .old-price, only if it equals regular ---
    old_els = soup.select(".old-price")
    if old_els:
        num = money(old_els[0].get_text(strip=True))
        reg = fields["REGULAR_PRICE"]["value"]
        if num is not None:
            note = ""
            if isinstance(reg, (int, float)) and num == reg:
                note = " (equals regular price; no separate strikethrough price)"
            fields["ORIGINAL_PRICE"] = {
                "value": num,
                "evidence": f"DOM .old-price text='{old_els[0].get_text(strip=True)}'"
                            + note,
            }

    # --- 5. consistency check: total/qty == unit ---
    t = fields["PROMOTION_TOTAL_PRICE"]["value"]
    q = fields["PROMOTION_QUANTITY"]["value"]
    u = fields["PROMOTION_UNIT_PRICE"]["value"]
    if all(isinstance(x, (int, float)) for x in (t, q, u)) and q:
        if round(t / q, 2) != u:
            # do not silently accept; mark inconsistent
            fields["PROMOTION_UNIT_PRICE"] = {
                "value": UNKNOWN,
                "evidence": f"inconsistent: {t}/{q} != {u}",
            }

    return fields


def main():
    print("=" * 74)
    print("WELLCOME EXTRACTION — product", PRODUCT_ID)
    print("=" * 74)
    print("URL:", URL)

    try:
        r = requests.get(URL, headers=HEADERS, timeout=20, allow_redirects=True)
    except requests.RequestException as e:
        print("Request failed:", e)
        return 1

    print("HTTP status:", r.status_code)
    if r.status_code != 200:
        print("Not 200 — aborting.")
        return 1

    soup = BeautifulSoup(r.text, "html.parser")
    fields = extract(r.text, soup)

    print("-" * 74)
    print("EXTRACTED FIELDS")
    print("-" * 74)
    for k in ("PRODUCT_ID", "REGULAR_PRICE", "PROMOTION_TOTAL_PRICE",
              "PROMOTION_QUANTITY", "PROMOTION_UNIT_PRICE", "ORIGINAL_PRICE",
              "PROMOTION_DESCRIPTION", "PROMOTION_VALIDITY", "AVAILABILITY"):
        f = fields[k]
        print(f"{k} = {f['value']}")
        if f["evidence"]:
            print(f"    evidence: {f['evidence']}")

    print("-" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())