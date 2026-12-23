"""Explicit session dates; no trades, public uploads, or live spreadsheet writes."""
from __future__ import annotations
import argparse
from datetime import date, datetime, time as wall_time, timedelta
import os
from pathlib import Path
from zoneinfo import ZoneInfo
from .data import DataError, Massive, read_json, save_json, validate_daily
from .breadth import calculate

ET = ZoneInfo("America/New_York")


def sessions(through: date, count: int):
    import pandas_market_calendars as mcal
    schedule = mcal.get_calendar("NYSE").schedule(
        start_date=through - timedelta(days=count * 2 + 30), end_date=through)
    days = [d.date() for d in schedule.index]
    if not days or days[-1] != through or len(days) < count:
        raise DataError("Target must be a US exchange trading session")
    # EOD-only plan: conservatively wait until 20:30 New York time.
    now = datetime.now(ET)
    if through > now.date() or (through == now.date() and now.time() < wall_time(20, 30)):
        raise DataError("Target EOD data not yet due; retry after 20:30 ET")
    return [str(d) for d in days[-count:]]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local" / "share" / "journey-mm")
    sub = parser.add_subparsers(dest="command", required=True)
    collect = sub.add_parser("collect", help="Download missing daily snapshots")
    collect.add_argument("--through", type=date.fromisoformat, required=True)
    collect.add_argument("--sessions", type=int, default=63)
    collect.add_argument("--refresh-target", action="store_true")
    calc = sub.add_parser("calculate", help="Calculate one session from cached bars")
    calc.add_argument("--date", type=date.fromisoformat, required=True)
    calc.add_argument("--sessions", type=int, choices=[63, 252], default=63)
    calc.add_argument("--common", action="store_true", help="Also evaluate shared dollar-volume universe separately")
    calc.add_argument("--offline", action="store_true", help="Reuse saved target reference and splits")
    args = parser.parse_args(argv)
    root = args.data_dir
    try:
        if args.command == "collect":
            if not 1 <= args.sessions <= 450:
                raise DataError("Sessions must be between 1 and 450")
            days = sessions(args.through, args.sessions)
            api = Massive(os.getenv("MASSIVE_API_KEY", ""))
            for day in days:
                path = root / "daily" / f"{day}.json.gz"
                if path.exists() and not (args.refresh_target and day == days[-1]):
                    validate_daily(read_json(path), day=day)
                    continue
                data = api.daily(day)
                validate_daily(data, day=day)
                save_json(path, data)
                print(f"Stored {day}", flush=True)
            print(f"Complete: {len(days)} sessions available")
        else:
            days = sessions(args.date, args.sessions)
            snapshots = [validate_daily(read_json(root / "daily" / f"{d}.json.gz"), day=d) for d in days]
            suffix = f"{days[0]}_{days[-1]}.json.gz"
            ticker_path = root / "reference" / f"{days[-1]}.json.gz"
            split_path = root / "splits" / suffix
            if args.offline:
                reference, splits = read_json(ticker_path), read_json(split_path)
            else:
                api = Massive(os.getenv("MASSIVE_API_KEY", ""))
                reference, splits = api.tickers(days[-1]), api.splits(days[0], days[-1])
            if not args.offline:
                # Cache complete fetched reference data even if a later
                # calculation guard rejects it; diagnose without refetching.
                save_json(ticker_path, reference)
                save_json(split_path, splits)
            result = calculate(days, snapshots, reference, splits, include_common=args.common)
            suffix = "-common" if args.common else ""
            save_json(root / "results" / f"{days[-1]}{suffix}.json.gz", result)
            print("Pilot result saved privately; no live spreadsheet changes")
        return 0
    except DataError as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
