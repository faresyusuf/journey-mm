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


def common_liquidity(series, kind):
    """Return status and number of observed sessions used for ADV20.

    A short leading history is permitted (e.g., a recent listing). Do not
    silently interpret a hole in an established history as a new listing.
    """
    today = series[-1]
    if kind not in STOCK_TYPES or today is None or today[3] < 2:
        return "ineligible", 0
    first = next(i for i, bar in enumerate(series) if bar is not None)
    tail = series[max(first, len(series) - 20):]
    if any(bar is None for bar in tail):
        return "missing_history", len(tail)
    # Close × volume estimates dollar turnover; do not mix RTH-only VWAP
    # with all-session volume. Split-adjustment cancels in this product.
    dollar_volume = mean(bar[3] * bar[4] for bar in tail)
    return ("eligible" if dollar_volume > 750_000 else "ineligible"), len(tail)


def calculate(days, snapshots, reference, split_rows, *, include_common=False):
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
    ambiguous_splits = set()
    for event in split_rows:
        symbol, execution = event.get("ticker"), event.get("execution_date")
        if not isinstance(symbol, str) or not isinstance(execution, str) or not days[0] <= execution <= days[-1]:
            raise DataError("Invalid split range")
        key = (symbol, execution)
        if key in seen:
            # Multiple events on one effective date are ambiguous without
            # reviewing the corporate action. Exclude only that symbol.
            ambiguous_splits.add(symbol)
        seen.add(key)
        ratio = numeric(event.get("split_to"), positive=True) / numeric(event.get("split_from"), positive=True)
        splits[symbol].append((execution, ratio))
    breadth = {name: dict(above=0, below=0, equal=0) for name in ("Sector2_market", "Sector_market")}
    hits = {name: [] if len(days) >= n else None for name, n in SCANS.items()}
    hits["Up20pct5days"] = []
    eligible = {"Sector2_market": 0, "Sector_market": 0, **{name: 0 for name in hits}}
    no_history = 0
    unmatched = 0
    split_excluded = 0
    common = {"universe_count": 0, "short_volume_history": 0, "missing_volume_history": 0,
              "sma20": {"above": 0, "below": 0, "equal": 0},
              "eligible": {"sma20": 0, **{name: 0 for name in hits}}}
    common_hits = {name: [] if v is not None else None for name, v in hits.items()}
    for symbol, today in snapshots[-1].items():
        if symbol in ambiguous_splits:
            split_excluded += 1
            continue
        if symbol not in types:
            unmatched += 1
            continue
        series = adjust_history(days, [x.get(symbol) for x in snapshots], splits[symbol])
        if include_common:
            status, history = common_liquidity(series, types[symbol])
            if status == "missing_history":
                common["missing_volume_history"] += 1
            if status == "eligible":
                common["universe_count"] += 1
                if history < 20:
                    common["short_volume_history"] += 1
                if all(bar is not None for bar in series[-20:]):
                    sma20 = mean(bar[3] for bar in series[-20:])
                    common["eligible"]["sma20"] += 1
                    common["sma20"]["above" if today[3] > sma20 else "below" if today[3] < sma20 else "equal"] += 1
                if all(bar is not None for bar in series[-6:]):
                    common["eligible"]["Up20pct5days"] += 1
                    if today[3] >= series[-6][3] * 1.2:
                        common_hits["Up20pct5days"].append(symbol)
                for name, n in SCANS.items():
                    if common_hits[name] is None or any(bar is None for bar in series[-n:]):
                        continue
                    common["eligible"][name] += 1
                    high = name.startswith("NH")
                    index = 1 if high else 2
                    extreme = (max if high else min)(bar[index] for bar in series[-n:])
                    if today[index] == extreme:
                        common_hits[name].append(symbol)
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
    result = {
        "status": "pilot", "session": days[-1], "history_sessions": len(days),
        "bar_count": len(snapshots[-1]), "reference_unmatched": unmatched,
        "ambiguous_split_excluded": split_excluded,
        "missing_63_session_history": no_history,
        "breadth": breadth, "eligible": eligible,
        "scan_counts": {k: None if v is None else len(v) for k, v in hits.items()},
        "scan_tickers": {k: None if v is None else sorted(v) for k, v in hits.items()},
    }
    if include_common:
        counts = common["sma20"]
        denom = counts["above"] + counts["below"]
        counts["above_pct"] = 100 * counts["above"] / denom if denom else None
        common["scan_counts"] = {k: None if v is None else len(v) for k, v in common_hits.items()}
        common["scan_tickers"] = {k: None if v is None else sorted(v) for k, v in common_hits.items()}
        result["common_universe"] = common
    return result
