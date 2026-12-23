"""Pure EOD indicators. Inputs must be whole exchange sessions, oldest first."""
from __future__ import annotations
from collections import defaultdict
from statistics import mean, median
from .data import DataError, numeric

# Provisional Finviz stocks-only mapping; verify against source membership.
STOCK_TYPES = {"CS", "ADRC", "ADR"}
VOLUME_DAYS = 63
SCANS = {"NH20": 20, "NH50": 50, "NH": 252, "NL20": 20, "NL50": 50, "NL": 252}


def adjust_history(days, bars, splits):
    """Normalize past raw prices/volumes to target day's share basis, not today's."""
    events = sorted(splits, reverse=True)
    ratio = 1.0
    i = 0
    adjusted = []
    for day, bar in reversed(list(zip(days, bars))):
        while i < len(events) and day < events[i][0]:
            ratio *= events[i][1]
            i += 1
        adjusted.append(None if bar is None else
                        tuple(x / ratio for x in bar[:4]) + (bar[4] * ratio,))
    return adjusted[::-1]


def calculate(days, snapshots, reference, split_rows):
    if len(days) < VOLUME_DAYS or len(days) != len(snapshots):
        raise DataError("At least 63 complete trading sessions are required")
    if days != sorted(set(days)):
        raise DataError("Sessions must be unique and chronological")
    # A missing or unusually small market-wide response cannot turn into zero breadth.
    sizes = [len(x) for x in snapshots]
    for i, size in enumerate(sizes):
        nearby = sizes[max(0, i - 20):i] + sizes[i + 1:i + 21]
        typical = median(nearby)
        if not typical or size < typical * 0.8:
            raise DataError(f"Snapshot coverage below 80% of nearby median: {days[i]}")
    types = {}
    for row in reference:
        symbol, kind = row.get("ticker"), row.get("type")
        if not isinstance(symbol, str) or not symbol or symbol in types:
            raise DataError("Duplicate or missing reference ticker")
        types[symbol] = kind
    if not types or len(set(snapshots[-1]) & types.keys()) < 0.9 * len(snapshots[-1]):
        raise DataError("Reference coverage below 90% of today's bars")
    splits = defaultdict(list)
    seen = set()
    for event in split_rows:
        symbol, execution = event.get("ticker"), event.get("execution_date")
        if not isinstance(symbol, str) or not isinstance(execution, str) or not days[0] <= execution <= days[-1]:
            raise DataError("Invalid split range")
        key = (symbol, execution)
        if key in seen:
            raise DataError("Multiple split events for same symbol/date need review")
        seen.add(key)
        ratio = numeric(event.get("split_to"), positive=True) / numeric(event.get("split_from"), positive=True)
        splits[symbol].append((execution, ratio))
    breadth = {name: dict(above=0, below=0, equal=0) for name in ("Sector2_market", "Sector_market")}
    hits = {name: [] if len(days) >= n else None for name, n in SCANS.items()}
    hits["Up20pct5days"] = []
    eligible = {"Sector2_market": 0, "Sector_market": 0, **{name: 0 for name in hits}}
    no_history = 0
    unmatched = 0
    for symbol, today in snapshots[-1].items():
        if symbol not in types:
            unmatched += 1
            continue
        series = adjust_history(days, [x.get(symbol) for x in snapshots], splits[symbol])
        tail = series[-VOLUME_DAYS:]
        if any(b is None for b in tail):
            no_history += 1
            continue
        avg_volume = mean(b[4] for b in tail)
        close = today[3]
        sma = mean(b[3] for b in series[-20:])
        for name, min_price, min_vol in (("Sector2_market", 1, 50_000), ("Sector_market", 5, 500_000)):
            if close > min_price and avg_volume > min_vol:
                eligible[name] += 1
                breadth[name]["above" if close > sma else "below" if close < sma else "equal"] += 1
        if types[symbol] not in STOCK_TYPES or close <= 2 or avg_volume <= 750_000:
            continue
        if all(b is not None for b in series[-6:]):
            eligible["Up20pct5days"] += 1
            if close >= series[-6][3] * 1.2:
                hits["Up20pct5days"].append(symbol)
        if today[4] <= 400_000:
            continue
        for name, n in SCANS.items():
            if hits[name] is None or any(b is None for b in series[-n:]):
                continue
            eligible[name] += 1
            high = name.startswith("NH")
            index = 1 if high else 2
            extreme = (max if high else min)(b[index] for b in series[-n:])
            if today[index] == extreme:
                hits[name].append(symbol)
    if not eligible["Sector2_market"]:
        raise DataError("No eligible market breadth constituents")
    for counts in breadth.values():
        denom = counts["above"] + counts["below"]
        counts["above_pct"] = 100 * counts["above"] / denom if denom else None
    return {
        "status": "pilot", "session": days[-1], "history_sessions": len(days),
        "bar_count": len(snapshots[-1]), "reference_unmatched": unmatched,
        "missing_63_session_history": no_history,
        "breadth": breadth, "eligible": eligible,
        "scan_counts": {k: None if v is None else len(v) for k, v in hits.items()},
        "scan_tickers": {k: None if v is None else sorted(v) for k, v in hits.items()},
    }
