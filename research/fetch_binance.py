"""Download public 15-minute candles from Binance (no account or key needed).

    python research/fetch_binance.py --symbols BTCUSDT PAXGUSDT --start 2022-01-01

Writes data/research/<SYMBOL>_15m.csv with columns time,open,high,low,close,volume
(time = bar open, epoch seconds, UTC). Re-running only downloads what is missing.
PAXG is a gold-backed token that tracks spot gold; it is the free stand-in for XAUUSD here.
"""
import argparse
import csv
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

API = "https://data-api.binance.vision/api/v3/klines"
STEP = 900


def fetch(symbol, start_ms, end_ms):
    url = f"{API}?symbol={symbol}&interval=15m&limit=1000&startTime={start_ms}&endTime={end_ms}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # network hiccup: back off and retry
            wait = 2 ** attempt
            print(f"  retry in {wait}s ({e})", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["BTCUSDT", "PAXGUSDT"])
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--out", default="data/research")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    now_ms = int(time.time() * 1000)
    for sym in a.symbols:
        path = os.path.join(a.out, f"{sym}_15m.csv")
        rows = {}
        if os.path.exists(path):
            with open(path) as f:
                for r in csv.DictReader(f):
                    rows[int(r["time"])] = r
        start = int(datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc).timestamp())
        if rows:
            start = max(start, max(rows) - 4 * STEP)
        cur = start * 1000
        n0 = len(rows)
        while cur < now_ms:
            batch = fetch(sym, cur, now_ms)
            if not batch:
                break
            for k in batch:
                t = k[0] // 1000
                if (k[6] + 1) > now_ms:      # still-forming candle: skip
                    continue
                rows[t] = {"time": t, "open": k[1], "high": k[2], "low": k[3], "close": k[4], "volume": k[5]}
            cur = batch[-1][0] + STEP * 1000
            if len(batch) < 1000:
                break
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["time", "open", "high", "low", "close", "volume"])
            w.writeheader()
            for t in sorted(rows):
                w.writerow(rows[t])
        first = datetime.fromtimestamp(min(rows), tz=timezone.utc).date()
        last = datetime.fromtimestamp(max(rows), tz=timezone.utc)
        print(f"{sym}: {len(rows)} bars ({len(rows) - n0} new) {first} -> {last:%Y-%m-%d %H:%M} UTC -> {path}")


if __name__ == "__main__":
    main()
