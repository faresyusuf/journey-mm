"""Private, date-partitioned Massive cache. No external writes beyond local cache."""
from __future__ import annotations
import gzip
import json
import math
import os
import tempfile
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class DataError(ValueError):
    pass


def save_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as out:
                out.write(json.dumps(data, allow_nan=False, separators=(",", ":")).encode())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_json(path: Path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        raise DataError(f"Missing or invalid private cache: {path.name}") from None


def numeric(value, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise DataError("Invalid numeric value")
    if value < 0 or (positive and value == 0):
        raise DataError("Invalid price or volume")
    return float(value)


def validate_daily(payload, min_rows=1000, day=None):
    if (not isinstance(payload, dict) or payload.get("status") != "OK" or payload.get("adjusted") is not False
            or not isinstance(payload.get("results"), list)):
        raise DataError("Daily response is not successful unadjusted data")
    rows = payload["results"]
    if payload.get("resultsCount") != len(rows) or len(rows) < min_rows:
        raise DataError("Daily response coverage/count failed")
    bars = {}
    for row in rows:
        if not isinstance(row, dict):
            raise DataError("Invalid daily row")
        if day is not None:
            # Massive identifies grouped bars by trade date, not request time.
            # Add three hours before converting to ET (provider's documented rule).
            stamp = numeric(row.get("t"), positive=True)
            try:
                session = str((datetime.fromtimestamp(stamp / 1000, timezone.utc)
                               + timedelta(hours=3)).astimezone(ZoneInfo("America/New_York")).date())
            except (OverflowError, OSError, ValueError):
                raise DataError("Invalid daily timestamp") from None
            if session != day:
                raise DataError(f"Daily bar session mismatch for {day}")
        ticker = row.get("T")
        if not isinstance(ticker, str) or not ticker or ticker in bars:
            raise DataError("Missing or duplicate ticker")
        o, h, l, c = (numeric(row.get(k), positive=True) for k in ("o", "h", "l", "c"))
        v = numeric(row.get("v"))
        if l > min(o, c) or h < max(o, c) or h < l:
            raise DataError("Inconsistent OHLC")
        bars[ticker] = (o, h, l, c, v)
    return bars


class Massive:
    BASE = "https://api.massive.com"

    def __init__(self, key: str):
        if not key:
            raise DataError("Set MASSIVE_API_KEY locally before fetching")
        self.key = key
        self.last_request = None

    def get(self, path: str, **params):
        url = self.BASE + path if path.startswith("/") else path
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "api.massive.com":
            raise DataError("Unexpected API pagination host")
        if params:
            url += ("&" if parsed.query else "?") + urlencode(params)
        # A request every 13 seconds leaves headroom below five/minute.
        for attempt in range(3):
            if self.last_request is not None:
                time.sleep(max(0, 13 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            req = Request(url, headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json"})
            try:
                with urlopen(req, timeout=60) as response:
                    payload = json.load(response)
            except HTTPError as exc:
                if exc.code == 429 or 500 <= exc.code < 600:
                    if attempt < 2:
                        time.sleep(60 if exc.code == 429 else 5)
                        continue
                raise DataError(f"Massive HTTP {exc.code}; no output published") from None
            except (URLError, TimeoutError, ValueError):
                if attempt < 2:
                    continue
                raise DataError("Massive request failed; no output published") from None
            if not isinstance(payload, dict) or payload.get("status") != "OK":
                raise DataError("Massive API returned non-OK status")
            return payload
        raise DataError("Massive retry limit reached")

    def pages(self, path: str, **params):
        result, seen = [], set()
        while path:
            if path in seen:
                raise DataError("Repeated pagination URL")
            seen.add(path)
            page = self.get(path, **params)
            rows = page.get("results", [])
            if not isinstance(rows, list):
                raise DataError("Invalid paginated response")
            if "count" in page and page["count"] != len(rows):
                raise DataError("Paginated response count mismatch")
            result.extend(rows)
            path = page.get("next_url")
            params = {}
        return result

    def daily(self, day: str):
        return self.get(f"/v2/aggs/grouped/locale/us/market/stocks/{day}",
                        adjusted="false", include_otc="false")

    def splits(self, start: str, end: str):
        return self.pages("/stocks/v1/splits", **{
            "execution_date.gte": start, "execution_date.lte": end, "limit": 5000})

    def tickers(self, day: str):
        return self.pages("/v3/reference/tickers", market="stocks", active="true",
                          date=day, limit=1000, sort="ticker", order="asc")
