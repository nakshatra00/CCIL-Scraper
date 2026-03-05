"""
CCIL India - RBI NDS-OM Scraper
Scrapes the Regular Market (Home Page) data from the CCIL NDS-OM portal
using the direct API approach — no Selenium needed.

How it works:
  1. Opens a requests.Session to replicate a real browser session.
  2. Makes a GET request to the main page to obtain session cookies (JSESSIONID etc.).
  3. Extracts the Liferay portlet instance ID (p_p_id) from page HTML.
  4. Makes a POST request to the resource endpoint (p_p_resource_id=ndsom).
  5. Parses the JSON response and saves data to a CSV file.

Output: ccil_regular_market_<YYYYMMDD_HHMMSS>.csv
"""

import requests
import json
import csv
import re
import sys
from datetime import datetime

# ── Constants ────────────────────────────────────────────────────────────────
BASE_URL = "https://www.ccilindia.com"
PAGE_URL = f"{BASE_URL}/web/ccil/rbi-nds-om1"
RESOURCE_URL = f"{BASE_URL}/rbi-nds-om1"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": PAGE_URL,
}

# Maps user-friendly name → p_p_resource_id parameter
RESOURCE_MAP = {
    "regular":   "ndsom",
    "odd_lot":   "oddLot",
    "whenissued_reissues": "ndsom",   # same resource, different book_indc in response
    "whenissued_newissues": "ndsom",
}

# ── Helpers ──────────────────────────────────────────────────────────────────

def get_session_and_portlet_id():
    """
    Load the main page to:
      1. Acquire session cookies (JSESSIONID, COOKIE_SUPPORT, etc.)
      2. Extract the Liferay portlet instance ID (p_p_id) from the page HTML.
    """
    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"[1/4] Loading page to obtain session cookies: {PAGE_URL}")
    resp = session.get(PAGE_URL, timeout=30)
    resp.raise_for_status()

    # The portlet instance ID looks like:
    # com_ccil_ndsom_entire_CCILNdsOM_EntirePortlet_INSTANCE_<random>
    pattern = r'(com_ccil_ndsom_entire_CCILNdsOM_EntirePortlet_INSTANCE_\w+)'
    match = re.search(pattern, resp.text)

    if not match:
        # Fallback: use the known instance ID observed during inspection
        portlet_id = "com_ccil_ndsom_entire_CCILNdsOM_EntirePortlet_INSTANCE_zavb"
        print(f"   ⚠  Could not extract portlet ID from page. Using fallback: {portlet_id}")
    else:
        portlet_id = match.group(1)
        print(f"   ✓  Portlet ID found: {portlet_id}")

    print(f"   ✓  Cookies obtained: {list(session.cookies.keys())}")
    return session, portlet_id


def fetch_ndsom_data(session, portlet_id, resource_id="ndsom"):
    """
    POST to the Liferay resource endpoint to fetch raw market data.
    Returns the parsed list of bond records.
    """
    params = {
        "p_p_id":          portlet_id,
        "p_p_lifecycle":   "2",       # 2 = RESOURCE phase in Liferay
        "p_p_state":       "normal",
        "p_p_mode":        "view",
        "p_p_resource_id": resource_id,
        "p_p_cacheability": "cacheLevelPage",
    }

    print(f"[2/4] Calling API endpoint with resource_id={resource_id!r} ...")
    resp = session.post(RESOURCE_URL, params=params, data="", timeout=30)
    resp.raise_for_status()

    print(f"   ✓  HTTP {resp.status_code} — Content-Length: {len(resp.content)} bytes")

    try:
        outer = resp.json()
    except Exception as e:
        print(f"   ✗  Failed to parse outer JSON: {e}")
        print(f"   Raw response (first 500 chars):\n{resp.text[:500]}")
        sys.exit(1)

    # The actual data is a stringified JSON array inside "result1"
    raw_result = outer.get("result1", "[]")
    try:
        records = json.loads(raw_result)
    except Exception as e:
        print(f"   ✗  Failed to parse result1 JSON: {e}")
        print(f"   result1 snippet: {raw_result[:300]}")
        sys.exit(1)

    print(f"   ✓  Fetched {len(records)} records.")
    return records


def records_to_csv(records, output_path):
    """
    Write the list of bond records to a CSV file.
    Maps raw JSON field names → human-readable column headers.
    """
    FIELD_MAP = {
        "ismt_idnt":       "Security Description",
        "ttc":             "Trades",
        "tta":             "TTA (Cr)",
        "op":              "Open",
        "hi":              "High",
        "lo":              "Low",
        "ltp":             "LTP",
        "lty":             "Last Trade Yield (%)",
        "prev_trad_rate":  "Prev Trade Rate",
        "trade_yeild":     "Trade Yield",
        "mrkt_indc":       "Market Indicator",
        "book_indc":       "Book Indicator",
        "arrow":           "Trend Arrow",
        "indicator":       "Instrument Type",
    }

    if not records:
        print("   ⚠  No records to write.")
        return

    # Determine which fields are actually present in the data
    all_fields = list(records[0].keys())
    fieldnames_raw = [f for f in FIELD_MAP if f in all_fields]
    # Include any extra fields not in our map
    extra = [f for f in all_fields if f not in FIELD_MAP]
    fieldnames_raw += extra

    print(f"[3/4] Writing {len(records)} rows to: {output_path}")

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=fieldnames_raw,
            extrasaction="ignore",
        )
        # Write a header row using friendly names where available
        friendly_header = {k: FIELD_MAP.get(k, k) for k in fieldnames_raw}
        writer.writerow(friendly_header)
        writer.writerows(records)

    print(f"   ✓  CSV saved: {output_path}")


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = f"ccil_regular_market_{timestamp}.csv"

    session, portlet_id = get_session_and_portlet_id()
    records = fetch_ndsom_data(session, portlet_id, resource_id="ndsom")

    # Filter to Regular Market only (book_indc == "RGLR")
    regular = [r for r in records if r.get("book_indc") == "RGLR"]
    print(f"[*]  Regular Market records: {len(regular)} (out of {len(records)} total)")

    records_to_csv(regular, output_file)

    print(f"\n[4/4] Done! Open {output_file} to view the data.")
    print("\nSample (first 3 rows):")
    for row in regular[:3]:
        print(f"  {row.get('ismt_idnt')} | Trades: {row.get('ttc')} | LTP: {row.get('ltp')}")


if __name__ == "__main__":
    main()
