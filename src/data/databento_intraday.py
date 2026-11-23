"""Databento minute bars around earnings calls (Design E, intraday reaction).

    export DATABENTO_API_KEY=db-...           # never commit the key
    python -m src.data.databento_intraday --calls calls.csv              # cost estimate only
    python -m src.data.databento_intraday --calls calls.csv --download --max-cost 5

calls.csv needs two columns:
    ticker        exchange ticker, e.g. AAPL
    call_start    call start time with time zone, e.g. 2020-01-28 22:30:00+00:00
                  (naive times are read as UTC; CIQ mostimportantdateutc +
                  mostimportanttimeutc are in UTC)

Databento bills per byte, so the script always prices the request first with
metadata.get_cost and downloads only with --download, and only if the total is
under --max-cost (USD).

Defaults: dataset XNAS.ITCH (Nasdaq TotalView, history from May 2018, covers
NYSE-listed names traded on Nasdaq, including pre- and post-market), schema
ohlcv-1m, window from 60 minutes before to 180 minutes after the call start.
Calls usually happen outside regular hours, so expect sparse bars; for a
consolidated tape try --dataset EQUS.MINI (shorter history).

Output: data/raw/databento_<schema>_<dataset>.parquet, one row per bar, with
the ticker and call_start it belongs to.
"""
from __future__ import annotations

import argparse
import os

import pandas as pd

from .common import RAW_DIR, log, save, setup_logging


def load_calls(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = {"ticker", "call_start"} - set(df.columns)
    if missing:
        raise SystemExit(f"{path} is missing columns: {', '.join(sorted(missing))}")
    ts = pd.to_datetime(df["call_start"], utc=True)
    df = df.assign(ticker=df["ticker"].str.upper().str.strip(), call_start=ts)
    return df.dropna(subset=["ticker", "call_start"]).drop_duplicates(["ticker", "call_start"])


def windows(calls: pd.DataFrame, before: int, after: int) -> pd.DataFrame:
    return calls.assign(start=calls["call_start"] - pd.Timedelta(minutes=before),
                        end=calls["call_start"] + pd.Timedelta(minutes=after))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--calls", required=True, help="CSV with ticker and call_start")
    p.add_argument("--dataset", default="XNAS.ITCH")
    p.add_argument("--schema", default="ohlcv-1m")
    p.add_argument("--before", type=int, default=60, help="minutes before call start")
    p.add_argument("--after", type=int, default=180, help="minutes after call start")
    p.add_argument("--limit", type=int, help="only the first N calls (for a trial run)")
    p.add_argument("--download", action="store_true", help="download after the cost check")
    p.add_argument("--max-cost", type=float, default=1.0, help="refuse to download above this USD total")
    p.add_argument("--out", default=str(RAW_DIR))
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    setup_logging(a.verbose)

    key = os.environ.get("DATABENTO_API_KEY")
    if not key:
        raise SystemExit("Set DATABENTO_API_KEY in your environment (never in the repo).")
    import databento as db

    client = db.Historical(key)
    calls = windows(load_calls(a.calls), a.before, a.after)
    if a.limit:
        calls = calls.head(a.limit)
    log.info("%d call windows, %s %s, %d min before to %d min after",
             len(calls), a.dataset, a.schema, a.before, a.after)

    # 1) Price every window before spending anything.
    costs = []
    for r in calls.itertuples():
        c = client.metadata.get_cost(dataset=a.dataset, symbols=[r.ticker], schema=a.schema,
                                     stype_in="raw_symbol", start=r.start.isoformat(),
                                     end=r.end.isoformat())
        costs.append(float(c))
    calls = calls.assign(est_cost_usd=costs)
    total = calls["est_cost_usd"].sum()
    print(f"\nEstimated cost: ${total:,.4f} for {len(calls)} windows "
          f"(mean ${calls['est_cost_usd'].mean():,.4f} per call)\n")
    if not a.download:
        print("Cost check only. Re-run with --download (and --max-cost) to fetch the data.")
        return
    if total > a.max_cost:
        raise SystemExit(f"Estimated ${total:,.2f} is above --max-cost ${a.max_cost:,.2f}; not downloading.")

    # 2) Download one window per request, so a bad ticker does not sink the batch.
    parts, failed = [], []
    for i, r in enumerate(calls.itertuples(), 1):
        try:
            data = client.timeseries.get_range(dataset=a.dataset, symbols=[r.ticker], schema=a.schema,
                                               stype_in="raw_symbol", start=r.start.isoformat(),
                                               end=r.end.isoformat())
            df = data.to_df().reset_index()
            if df.empty:
                continue
            df["ticker"] = r.ticker
            df["call_start"] = r.call_start
            df["minutes_from_call"] = (df["ts_event"] - r.call_start).dt.total_seconds() / 60
            parts.append(df)
        except Exception as e:  # noqa: BLE001
            failed.append((r.ticker, r.call_start, str(e)[:200]))
        if i % 25 == 0:
            log.info("  %d / %d windows", i, len(calls))
    if failed:
        log.warning("%d windows failed, first few: %s", len(failed), failed[:5])
    if not parts:
        raise SystemExit("No bars returned.")
    out = pd.concat(parts, ignore_index=True)
    save(out, f"databento_{a.schema.replace('-', '')}_{a.dataset.replace('.', '_').lower()}", a.out)


if __name__ == "__main__":
    main()
