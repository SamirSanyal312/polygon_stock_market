import os
import csv
import time
import math
import requests
from datetime import datetime
from dotenv import load_dotenv
load_dotenv()

POLYGON_API_KEY = os.getenv("poly_api_key")
if not POLYGON_API_KEY:
    raise SystemExit("Set POLYGON_API_KEY environment variable before running.")

OUTPUT_CSV = "polygon_tickers.csv"

BASE = "https://api.polygon.io/v3/reference/tickers"
PARAMS = {
    "market": "stocks",
    "active": "true",
    "order": "asc",
    "limit": "1000",      # max per Polygon docs
    "sort": "ticker",
}

# Fields to keep in the CSV (add/remove as you like)
CSV_FIELDS = [
    "ticker",
    "name",
    "market",
    "locale",
    "primary_exchange",
    "type",
    "active",
    "currency_name",
    "cik",
    "composite_figi",
    "share_class_figi",
    "last_updated_utc",
]

# Backoff controls
MAX_RETRIES_PER_PAGE = 6          # exponential backoff tries for 5xx or network issues
BASE_BACKOFF_SECONDS = 2
RATE_LIMIT_SLEEP_SECONDS = 65     # free tier is 5 req/min; waiting a bit over 1 minute is safe
POLITE_PACING_SECONDS = 0.2       # small delay between successful pages

def fetch_all_tickers():
    """Yield pages of results from Polygon, with pagination and backoff."""
    # First page URL
    url = BASE
    params = PARAMS.copy()

    while True:
        # Try this page with retries for transient errors
        for attempt in range(MAX_RETRIES_PER_PAGE):
            try:
                resp = requests.get(url, params={**params, "apiKey": POLYGON_API_KEY}, timeout=30)
            except requests.RequestException as e:
                sleep_for = BASE_BACKOFF_SECONDS * (2 ** attempt)
                print(f"Network error: {e}. Retrying in {sleep_for:.0f}s...")
                time.sleep(sleep_for)
                continue

            # Handle non-JSON edge cases
            try:
                data = resp.json()
            except ValueError:
                sleep_for = BASE_BACKOFF_SECONDS * (2 ** attempt)
                print(f"Non-JSON response (HTTP {resp.status_code}). Retrying in {sleep_for:.0f}s...")
                time.sleep(sleep_for)
                continue

            # Rate limit or API-declared error
            if resp.status_code == 429 or data.get("status") == "ERROR":
                err_msg = data.get("error") or f"HTTP {resp.status_code}"
                print(f"Rate limited or API error: {err_msg}. Waiting {RATE_LIMIT_SLEEP_SECONDS}s then retrying...")
                time.sleep(RATE_LIMIT_SLEEP_SECONDS)
                # retry same URL without advancing
                continue

            # Retry 5xx with backoff
            if 500 <= resp.status_code < 600:
                sleep_for = BASE_BACKOFF_SECONDS * (2 ** attempt)
                print(f"Server error HTTP {resp.status_code}. Retrying in {sleep_for:.0f}s...")
                time.sleep(sleep_for)
                continue

            # All good
            break
        else:
            raise RuntimeError("Exceeded max retries for a page; aborting.")

        # Yield the page’s results (may be empty)
        yield data.get("results", [])

        # Figure out next page URL
        next_url = data.get("next_url")
        if not next_url:
            return

        # next_url usually lacks the apiKey; we’ll follow it as the base URL and pass apiKey in params again
        url = next_url
        params = {}  # next_url already contains all query params (except apiKey)
        time.sleep(POLITE_PACING_SECONDS)

def main():
    total = 0
    written = 0
    seen = set()  # avoid duplicates if API returns overlaps (rare, but cheap to guard)

    print("Fetching tickers from Polygon...")
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()

        for page in fetch_all_tickers():
            total += len(page)
            for item in page:
                t = item.get("ticker")
                if not t or t in seen:
                    continue
                seen.add(t)

                row = {k: item.get(k, "") for k in CSV_FIELDS}
                writer.writerow(row)
                written += 1

            print(f"Fetched so far: {total} items seen, {written} unique written...")

    print(f"\nDone. Wrote {written} unique tickers to {OUTPUT_CSV}.")

if __name__ == "__main__":
    main()