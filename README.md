# journey-mm

Independent end-of-day market breadth research using Massive (Stocks Basic).
**Pilot only**: no trading, broker, or production spreadsheet integration. These
are candidate calculations, not a validated substitute for Finviz.

## Setup

Python 3.11 or later:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Provide your own Massive key in the environment as `MASSIVE_API_KEY`. On macOS
zsh, enter it without displaying it or storing it in shell history:

```zsh
read -rs 'MASSIVE_API_KEY?Massive API key: '; echo
export MASSIVE_API_KEY
```

All downloaded data and derived results default to a private local folder,
`~/.local/share/journey-mm`. Override with `--data-dir` before the command.
Keep private data, outputs and keys out of Git, GitHub Actions logs, caches,
artifacts and public issues. The repository contains only code and synthetic
test data. Read the provider's terms and use a plan appropriate to your use.

## Trial

Choose a completed US trading date (example only):

```sh
journey-mm collect --through 2026-12-22 --sessions 63
journey-mm calculate --date 2026-12-22 --sessions 63
journey-mm calculate --date 2026-12-22 --sessions 63 --offline
```

The first download takes roughly 14 minutes at one request every 13 seconds.
The calculation also requests that date's paginated ticker metadata and split
events, which can take another few minutes. The offline command replays the
cached inputs without network access. For the next session use its date and
collect a rolling 63 sessions again: existing valid snapshots are reused and
only missing ones are downloaded. To recover a missing historical day, use its
date; holidays and weekends are rejected. Use `--refresh-target` to explicitly
replace a previously downloaded daily snapshot. A refresh of the reference and
split data occurs each online calculation.

For 52-week high/low signals, collect 252 sessions and calculate with
`--sessions 252`. A 60-session comparison with full annual windows requires
311 sessions of history. All are within Basic's two-year history entitlement.
The free tier serves daily data only; the CLI refuses today's request before
20:30 ET (an extra 15 minutes after the provider's documented availability).

The result file is `results/YYYY-MM-DD.json.gz` under the private data directory.
It includes counts, eligible denominators, completeness diagnostics and ticker
lists. A failed download or coverage check does not publish a new result.
Rerunning the same date replaces that date's result atomically rather than
creating duplicates.

## Candidate indicator definitions

- Market breadth: closing price vs the inclusive 20-session SMA. Two
  price/average-volume profiles: >$1 / >50k shares, and >$5 / >500k shares.
  Equal-to-SMA constituents are counted separately; the above percentage
  denominator is above + below.
- Average volume: 63 sessions including target date, split-normalized.
- NH20/NH50/NH (and corresponding lows): current day's high/low equals the
  inclusive 20/50/252-session extreme. Current price >$2, average volume >750k,
  current-day volume >400k, common stock or common ADR.
- Up20pct5days: current close at least 20% above the close five exchange
  sessions earlier; price >$2, average volume >750k, common stock or common ADR.
- Raw OHLCV is unadjusted in the immutable-by-default cache. Split ratios
  effective by the analysis date normalize historical OHLC and volume to that
  date's share basis, avoiding stale split adjustments after a corporate action.

## Parity and limitations

Compare on matching exchange session dates before relying on results, ideally
60 sessions. The market profiles target breadth only, not sector breakdown:
provider sector taxonomy requires a separate validated mapping. Current
reference membership is taken as of the target date, rather than today's
membership. Ticker changes/mergers, IPO history, exchange and security-type
coverage, Finviz's exact volume window, 52-week definition, ties and signal
ranking can still differ. Finviz describes its 52-week signal list as capped
at 200; this pilot intentionally reports all matches. A symbol lacking the
required consecutive exchange sessions is excluded and missing history is
counted, never filled forward. With 63 bars, the 252-session scan returns null,
not zero. Coverage thresholds are conservative pilot guards, not proof of
complete data. Massive's volume includes extended-hours activity under its
current definitions, so volume-filter membership can differ from Finviz.
No sector/industry mapping or intraday data is inferred.

Next: verify with a real user-owned API key, compare private daily results
with the existing Finviz counts, add a private separate-sheet publisher once
the schema and coverage are validated, and then consider scheduling. CI tests
run offline only; no API keys are needed. A public hosted scheduled workflow
would need a compliant persistent private cache and careful data isolation.

## References

- [Massive grouped daily bars](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary)
- [Massive splits](https://massive.com/docs/rest/stocks/corporate-actions/splits)
- [Massive ticker reference](https://massive.com/docs/rest/stocks/tickers/all-tickers)
- [Basic EOD availability](https://massive.com/knowledge-base/article/on-the-free-basic-plan-when-can-i-pull-the-previous-trading-days-data)
- [Massive aggregate conventions](https://massive.com/knowledge-base/article/how-can-i-get-the-daily-prices-for-all-stocks-using-massives-market-data)
- [Finviz screener definitions](https://finviz.com/help/screener)

## Tests

```sh
python -m unittest discover -s tests -v
```

### Shared dollar-volume universe (separate pilot)

```sh
journey-mm calculate --date 2026-12-22 --sessions 63 --offline --common
```

The optional calculation keeps the original Finviz-style comparison intact and
writes `results/YYYY-MM-DD-common.json.gz` instead of replacing it. All common
universe metrics use the same admission rules: common stocks/common ADRs,
closing price at least $2, average daily dollar volume (close × volume) strictly
above $750,000 over the latest 20 exchange sessions including the target.
Close × volume is an estimated dollar turnover, not exact traded dollars.

A recent listing with fewer than 20 consecutive observed sessions uses its
available history, even one completed session. A missing bar after the first
observed bar within the relevant window is treated as incomplete history,
not as a new listing. A leading short history is not proof of an IPO. Each
indicator still requires its own complete lookback: SMA20/NH20 20 sessions,
NH50 50, NH 252; the five-session return requires today's close and the close
five sessions earlier. Report the common universe size and each indicator's
eligible denominator independently rather than counting insufficient history as
a failed signal. No extra per-scan price or volume gate is applied.

If more than one split event appears for the same symbol and effective date,
the affected symbol is excluded from both pilot universes and counted in
`ambiguous_split_excluded`; the remaining market is still evaluated. Resolving
that event requires separate corporate-action evidence. Complete reference and
split responses are saved privately before calculation so an offline run can
reproduce errors without repeating API requests.
