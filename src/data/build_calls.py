"""Build the call-level master table: one row per earnings call, with every link.

    python -m src.data.build_calls                 # every year found in data/raw
    python -m src.data.build_calls --years 2020    # one year, written as calls_2020.parquet

Reads the raw pulls in data/raw (never changes them) and writes
data/processed/calls.parquet. Every later step joins to this table: the LLM
scores on keydevid/transcriptid, fundamentals on (gvkey, datadate), I/B/E/S on
(ibes_ticker, ibes_pends), CRSP on permno.

How each link is made (all on the call date, so links that have ended are not used):
    gvkey        CIQ wrds_gvkey link valid on the call date; primary link first.
    permno       CCM link valid on the call date; linkprim P before C, linktype LC before LU.
    datadate     Compustat quarter whose report date rdq is within 5 days of the call
                 (closest wins). Only quarters with no rdq fall back to the latest
                 quarter end 1-100 days before the call. match_fundq says which rule.
    ibes_ticker  I/B/E/S-CRSP link valid on the call date, lowest (best) score first.
                 ibes_link_score is kept: 1 is a sure match, 5 a weak one.
    eps_*        I/B/E/S quarterly actual announced within 5 days of the call; the
                 consensus (fpi 6) is the last one dated before that announcement;
                 eps_surprise = actual - median, left empty if their currencies differ.
                 I/B/E/S restates past EPS for later splits, so after big reverse splits
                 the raw numbers can be in the millions: never compare eps_surprise across
                 firms or divide it by an unadjusted CRSP price. For a cross-firm measure
                 use suescore, I/B/E/S's own standardized surprise.
    returns      Event day 0 is the call date in New York time, or the next trading day
                 if the call starts at or after 16:00. Calls with no known time (CIQ
                 stores 00:00 UTC; call_after_close is empty) use the CIQ date. Abnormal
                 return = stock return minus the value-weighted return of all CRSP stocks
                 in the pull. car_m1p1 needs all 3 days; car_p2p61 (post-call drift) is
                 given with its day count n_p2p61 so you can set your own minimum.

What the table does not drop (decide in the analysis):
    prerecorded           CIQ lists some calls twice, live and pre-recorded, on the same day.
    n_calls_same_quarter  more than one call matched to the same firm-quarter.

The run prints the share of calls matched at each step. Expect permno and
returns well below 100%: CRSP covers only US-listed stocks, and our CRSP pull
keeps only ordinary common shares of US-incorporated firms (the standard
sample), so ADRs, REITs, funds and partnership units have a permno but no return.

Works on Python 3.7 with pandas 1.3 (the team server's g25 env) and newer.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .common import RAW_DIR, REPO_ROOT, log, setup_logging

PROCESSED_DIR = REPO_ROOT / "data" / "processed"
WINDOW = (-1, 61)  # trading days loaded around each call


# ---------------------------------------------------------------- helpers

def file_year(path: Path) -> int:
    """Year of a yearly raw file such as ciq_transcript_detail_20200101_20201231.parquet."""
    return int(re.search(r"_(\d{4})\d{4}_\d{8}\.parquet$", path.name).group(1))


def read_all(raw: Path, pattern: str, columns=None) -> pd.DataFrame:
    """Read and stack every raw file matching pattern (several date ranges are fine)."""
    files = sorted(raw.glob(pattern))
    if not files:
        raise SystemExit(f"No {pattern} in {raw}. Run python -m src.data.pull_all first.")
    return pd.concat([pd.read_parquet(f, columns=columns) for f in files], ignore_index=True)


def norm_gvkey(s: pd.Series) -> pd.Series:
    """gvkey as a 6-character string ('001690'), whatever type it was stored as."""
    s = s.astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    return s.where(~s.isin(["nan", "None", "NaN", "<NA>", ""])).str.zfill(6)


def to_date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce").dt.normalize()


def best_in_range(calls: pd.DataFrame, link: pd.DataFrame, on: str, start: str, end: str,
                  sort_by: list, keep: list) -> pd.DataFrame:
    """For each call, the link row valid on call_date, best by sort_by. Missing dates are open."""
    m = calls[["keydevid", on, "call_date"]].dropna(subset=[on]).merge(link, on=on)
    ok = ((m[start].isna() | (m[start] <= m["call_date"]))
          & (m[end].isna() | (m["call_date"] <= m[end])))
    m = m[ok].sort_values(["keydevid"] + sort_by).drop_duplicates("keydevid")
    return m[["keydevid"] + keep]


def closest(calls: pd.DataFrame, other: pd.DataFrame, on: str, date_col: str, max_days: int,
            keep: list) -> pd.DataFrame:
    """For each call, the row of `other` whose date_col is closest to call_date, within max_days.

    Ties go to the earlier date, since calls follow the release by a day at most.
    """
    m = calls[["keydevid", on, "call_date"]].dropna(subset=[on]).merge(other, on=on)
    m["_gap"] = (m["call_date"] - m[date_col]).dt.days
    m = m[m["_gap"].abs() <= max_days]
    m["_abs"] = m["_gap"].abs()
    m = m.sort_values(["keydevid", "_abs", "_gap"], ascending=[True, True, False])
    return m.drop_duplicates("keydevid")[["keydevid"] + keep]


# ---------------------------------------------------------------- inputs

def load_inputs(raw: Path) -> dict:
    log.info("Loading link tables, Compustat and I/B/E/S ...")
    gv = pd.read_parquet(raw / "ciq_gvkey_link.parquet")
    gv["gvkey"] = norm_gvkey(gv["gvkey"])
    gv["startdate"], gv["enddate"] = to_date(gv["startdate"]), to_date(gv["enddate"])
    gv["_prim"] = -pd.to_numeric(gv.get("primaryflag", 0), errors="coerce").fillna(0)

    ccm = pd.read_parquet(raw / "link_ccm.parquet")
    ccm["gvkey"] = norm_gvkey(ccm["gvkey"])
    ccm["linkdt"], ccm["linkenddt"] = to_date(ccm["linkdt"]), to_date(ccm["linkenddt"])
    ccm["_prim"] = ccm["linkprim"].map({"P": 0, "C": 1}).fillna(2)
    ccm["_type"] = ccm["linktype"].map({"LC": 0, "LU": 1}).fillna(2)
    ccm = ccm.rename(columns={"lpermno": "permno"}).dropna(subset=["permno"])
    ccm["permno"] = ccm["permno"].astype("int64")

    ib = pd.read_parquet(raw / "link_ibes_crsp.parquet")
    ib = ib.dropna(subset=["permno", "ticker"])
    ib["permno"] = ib["permno"].astype("int64")
    ib["sdate"], ib["edate"] = to_date(ib["sdate"]), to_date(ib["edate"])
    # The link is built from CRSP, so every live link "ends" on CRSP's last date
    # (2025-12-31 in the Dec 2026 pull). Treat those as open, so calls after it still
    # get a ticker. That date is the one most links end on in the table's last 2 months.
    tail = ib.loc[ib["edate"] >= ib["edate"].max() - pd.Timedelta(days=62), "edate"]
    if not tail.empty:
        ib.loc[ib["edate"] >= tail.mode().iloc[0], "edate"] = pd.NaT
    ib = ib.rename(columns={"ticker": "ibes_ticker", "score": "ibes_link_score"})

    fq = read_all(raw, "comp_fundq_*.parquet", ["gvkey", "datadate", "fyearq", "fqtr", "fyr", "rdq"])
    fq["gvkey"] = norm_gvkey(fq["gvkey"])
    fq["datadate"], fq["rdq"] = to_date(fq["datadate"]), to_date(fq["rdq"])
    fq = fq.drop_duplicates(["gvkey", "datadate"], keep="last")

    act = read_all(raw, "ibes_actuals_eps_*.parquet",
                   ["ticker", "pdicity", "pends", "anndats", "value", "curr_act"])
    act = act[act["pdicity"] == "QTR"].drop(columns="pdicity")
    act["pends"], act["anndats"] = to_date(act["pends"]), to_date(act["anndats"])
    act = act.dropna(subset=["anndats"]).drop_duplicates(["ticker", "pends", "anndats"])
    act = act.rename(columns={"ticker": "ibes_ticker", "pends": "ibes_pends",
                              "anndats": "ibes_anndats", "value": "eps_actual",
                              "curr_act": "eps_actual_currency"})

    cons = read_all(raw, "ibes_statsum_eps_*.parquet",
                    ["ticker", "fpi", "statpers", "fpedats", "numest", "meanest", "medest", "stdev",
                     "curcode"])
    cons = cons[cons["fpi"].astype(str).str.strip() == "6"].drop(columns="fpi")
    cons["statpers"], cons["fpedats"] = to_date(cons["statpers"]), to_date(cons["fpedats"])
    cons = cons.drop_duplicates(["ticker", "fpedats", "statpers"])
    cons = cons.rename(columns={"ticker": "ibes_ticker", "fpedats": "ibes_pends",
                                "numest": "eps_numest", "meanest": "eps_mean",
                                "medest": "eps_median", "stdev": "eps_stdev",
                                "curcode": "eps_consensus_currency"})

    sur = read_all(raw, "ibes_surprise_eps_*.parquet", ["ticker", "fiscalp", "anndats", "suescore"])
    sur = sur[sur["fiscalp"] == "QTR"].drop(columns="fiscalp")
    sur["anndats"] = to_date(sur["anndats"])
    sur = sur.dropna(subset=["anndats"]).drop_duplicates(["ticker", "anndats"])
    sur = sur.rename(columns={"ticker": "ibes_ticker", "anndats": "_sue_date"})

    return {"gv": gv, "ccm": ccm, "ib": ib, "fq": fq, "act": act, "cons": cons, "sur": sur}


def load_calls(path: Path) -> pd.DataFrame:
    want = ["transcriptid", "keydevid", "companyid", "companyname", "headline",
            "mostimportantdateutc", "mostimportanttimeutc", "audiolengthsec"]
    d = pd.read_parquet(path)
    d = d[[c for c in want if c in d.columns]].copy()
    date = to_date(d["mostimportantdateutc"])
    if "mostimportanttimeutc" in d:
        t = pd.to_timedelta(d["mostimportanttimeutc"].astype(str), errors="coerce")
        # CIQ stores exactly 00:00 UTC when it has no time (most pre-recorded calls),
        # so treat it as unknown rather than as 7-8 pm New York the evening before.
        t = t.where(t != pd.Timedelta(0))
    else:
        t = pd.Series(pd.NaT, index=d.index, dtype="timedelta64[ns]")
    d["call_time_utc"] = date + t
    d["prerecorded"] = d["headline"].str.contains("pre[ -]?recorded", case=False, na=False)
    ny = d["call_time_utc"].dt.tz_localize("UTC").dt.tz_convert("America/New_York")
    d["call_date"] = ny.dt.tz_localize(None).dt.normalize().fillna(date)
    d["call_after_close"] = (ny.dt.hour >= 16).where(t.notna())
    return d.drop(columns=["mostimportantdateutc", "mostimportanttimeutc"])


def load_crsp(raw: Path, years) -> pd.DataFrame | None:
    files = [f for f in sorted(raw.glob("crsp_dsf_ciz_*.parquet")) if file_year(f) in years]
    if not files:
        return None
    parts = [pd.read_parquet(f, columns=["permno", "dlycaldt", "dlyret", "dlycap"]) for f in files]
    parts = [x for x in parts if len(x)]  # e.g. a year CRSP has not published yet
    if not parts:
        return None
    d = pd.concat(parts, ignore_index=True)
    d = d.rename(columns={"dlycaldt": "date", "dlyret": "ret", "dlycap": "cap"})
    d["date"] = to_date(d["date"])
    d = d.dropna(subset=["permno", "date"]).drop_duplicates(["permno", "date"])
    d["permno"] = d["permno"].astype("int64")
    return d.sort_values(["permno", "date"]).reset_index(drop=True)


# ---------------------------------------------------------------- event returns

def event_returns(calls: pd.DataFrame, dsf: pd.DataFrame | None) -> pd.DataFrame:
    cols = ["keydevid", "event_date", "mktcap_m1", "ret_m1p1", "car_m1p1", "car_p2p61", "n_p2p61"]
    if dsf is None or dsf.empty:
        return pd.DataFrame(columns=cols)
    # Value-weighted market return from the same stocks, weighted by yesterday's cap.
    dsf["cap_lag"] = dsf.groupby("permno")["cap"].shift(1)
    v = dsf.dropna(subset=["ret", "cap_lag"])
    mkt = (v["ret"] * v["cap_lag"]).groupby(v["date"]).sum() / v.groupby("date")["cap_lag"].sum()

    cal = pd.DatetimeIndex(sorted(dsf["date"].unique()))
    tidx = pd.Series(np.arange(len(cal)), index=cal)
    dsf["t"] = dsf["date"].map(tidx)
    dsf["abn"] = dsf["ret"] - dsf["date"].map(mkt)

    c = calls.dropna(subset=["permno"])[["keydevid", "permno", "call_date", "call_after_close"]].copy()
    first_day = c["call_date"] + pd.to_timedelta((c["call_after_close"] == True).astype(int), unit="D")  # noqa: E712 (missing -> 0)
    pos = cal.searchsorted(first_day.values)  # first trading day on or after
    c = c[pos < len(cal)]
    c["t0"] = pos[pos < len(cal)]
    c["event_date"] = cal[c["t0"].values]
    c["permno"] = c["permno"].astype("int64")

    offs = np.arange(WINDOW[0], WINDOW[1] + 1)
    ev = c.loc[c.index.repeat(len(offs)), ["keydevid", "permno", "t0"]]
    ev["off"] = np.tile(offs, len(c))
    ev["t"] = ev["t0"] + ev["off"]
    ev = ev.merge(dsf[["permno", "t", "ret", "abn", "cap"]], on=["permno", "t"], how="left")

    def window(lo, hi, col):
        g = ev[(ev["off"] >= lo) & (ev["off"] <= hi)].groupby("keydevid")[col]
        return g.sum(min_count=1), g.count()

    out = c.set_index("keydevid")[["event_date"]]
    out["mktcap_m1"] = ev[ev["off"] == -1].set_index("keydevid")["cap"]
    car, n = window(-1, 1, "abn")
    out["car_m1p1"] = car.where(n == 3)
    lr = ev.assign(lr=np.log1p(ev["ret"]))
    g = lr[(lr["off"] >= -1) & (lr["off"] <= 1)].groupby("keydevid")["lr"]
    out["ret_m1p1"] = np.expm1(g.sum(min_count=1)).where(g.count() == 3)
    out["car_p2p61"], out["n_p2p61"] = window(2, 61, "abn")
    return out.reset_index()[cols]


# ---------------------------------------------------------------- build

def build_year(path: Path, inp: dict, raw: Path) -> pd.DataFrame:
    y = file_year(path)
    calls = load_calls(path)
    calls["companyid"] = pd.to_numeric(calls["companyid"], errors="coerce")
    gv = inp["gv"].assign(companyid=pd.to_numeric(inp["gv"]["companyid"], errors="coerce"))

    calls = calls.merge(best_in_range(calls, gv, "companyid", "startdate", "enddate",
                                      ["_prim"], ["gvkey"]), on="keydevid", how="left")
    calls = calls.merge(best_in_range(calls, inp["ccm"], "gvkey", "linkdt", "linkenddt",
                                      ["_prim", "_type"], ["permno"]), on="keydevid", how="left")
    calls["permno"] = calls["permno"].astype("Int64")  # stays an integer where missing

    # Fiscal quarter: by report date first; quarter end only where rdq is missing.
    fq = inp["fq"][inp["fq"]["datadate"].dt.year.between(y - 2, y + 1)]
    q_cols = ["datadate", "fyearq", "fqtr", "fyr", "rdq"]
    by_rdq = closest(calls, fq.dropna(subset=["rdq"]), "gvkey", "rdq", 5, q_cols)
    left = calls[~calls["keydevid"].isin(by_rdq["keydevid"])]
    m = left[["keydevid", "gvkey", "call_date"]].dropna(subset=["gvkey"]).merge(
        fq[fq["rdq"].isna()], on="gvkey")
    gap = (m["call_date"] - m["datadate"]).dt.days
    by_dd = (m[(gap >= 1) & (gap <= 100)].sort_values(["keydevid", "datadate"])
             .drop_duplicates("keydevid", keep="last")[["keydevid"] + q_cols])
    calls = calls.merge(pd.concat([by_rdq.assign(match_fundq="rdq"),
                                   by_dd.assign(match_fundq="datadate")], ignore_index=True),
                        on="keydevid", how="left")
    calls["n_calls_same_quarter"] = (calls.groupby(["gvkey", "datadate"])["keydevid"]
                                     .transform("count").where(calls["datadate"].notna()))

    # I/B/E/S: ticker, then the quarterly actual, its consensus and the surprise score.
    calls = calls.merge(best_in_range(calls, inp["ib"], "permno", "sdate", "edate",
                                      ["ibes_link_score"], ["ibes_ticker", "ibes_link_score"]),
                        on="keydevid", how="left")
    calls = calls.merge(closest(calls, inp["act"], "ibes_ticker", "ibes_anndats", 5,
                                ["ibes_pends", "ibes_anndats", "eps_actual", "eps_actual_currency"]),
                        on="keydevid", how="left")
    c = calls[["keydevid", "ibes_ticker", "ibes_pends", "ibes_anndats"]].dropna().merge(
        inp["cons"], on=["ibes_ticker", "ibes_pends"])
    c = (c[c["statpers"] < c["ibes_anndats"]].sort_values(["keydevid", "statpers"])
         .drop_duplicates("keydevid", keep="last"))
    calls = calls.merge(c[["keydevid", "statpers", "eps_numest", "eps_mean", "eps_median", "eps_stdev",
                           "eps_consensus_currency"]]
                        .rename(columns={"statpers": "eps_consensus_date"}), on="keydevid", how="left")
    same_cur = calls["eps_actual_currency"] == calls["eps_consensus_currency"]
    calls["eps_surprise"] = (calls["eps_actual"] - calls["eps_median"]).where(same_cur)
    calls = calls.merge(closest(calls, inp["sur"], "ibes_ticker", "_sue_date", 5, ["suescore"]),
                        on="keydevid", how="left")

    # Returns: load only the CRSP years this year's windows can touch.
    dsf = load_crsp(raw, {y - 1, y, y + 1})
    calls = calls.merge(event_returns(calls, dsf), on="keydevid", how="left")

    assert calls["keydevid"].is_unique, "a call matched twice; check the link de-duplication"
    calls.insert(0, "call_year", y)
    return calls


def report(df: pd.DataFrame) -> None:
    checks = {"gvkey": "gvkey", "permno": "permno", "Compustat quarter": "datadate",
              "I/B/E/S ticker": "ibes_ticker", "EPS actual": "eps_actual",
              "EPS consensus": "eps_median", "CAR[-1,+1]": "car_m1p1"}
    t = pd.DataFrame({k: df.groupby("call_year")[v].apply(lambda s: s.notna().mean())
                      for k, v in checks.items()})
    t.insert(0, "calls", df.groupby("call_year").size())
    tot = {k: df[v].notna().mean() for k, v in checks.items()}
    tot["calls"] = len(df)
    t.loc["all"] = pd.Series(tot)
    fmt = {k: "{:.0%}".format for k in checks}
    fmt["calls"] = "{:,.0f}".format
    print("\nShare of calls matched at each step:")
    print(t.to_string(formatters=fmt))
    if "match_fundq" in df:
        print("\nCompustat quarter matched by:", df["match_fundq"].value_counts().to_dict())
    dup = (df["n_calls_same_quarter"] > 1).sum()
    print(f"Calls that share a firm-quarter with another call: {dup:,} (column n_calls_same_quarter)")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--years", nargs="+", type=int, help="only these call years (default: all)")
    p.add_argument("--raw", default=str(RAW_DIR))
    p.add_argument("--out", default=None, help="output file (default data/processed/calls.parquet)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    setup_logging(a.verbose)

    raw = Path(a.raw)
    files = sorted(raw.glob("ciq_transcript_detail_*.parquet"))
    if a.years:
        files = [f for f in files if file_year(f) in a.years]
    if not files:
        raise SystemExit(f"No ciq_transcript_detail files for those years in {raw}.")
    inp = load_inputs(raw)
    parts = []
    for f in files:
        log.info("Building %s ...", file_year(f))
        parts.append(build_year(f, inp, raw))
    df = pd.concat(parts, ignore_index=True)

    if a.out:
        out = Path(a.out)
    else:
        name = "calls" if not a.years else "calls_" + "_".join(str(y) for y in sorted(a.years))
        out = PROCESSED_DIR / f"{name}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    report(df)
    log.info("Saved %s calls x %s columns -> %s", f"{len(df):,}", df.shape[1], out)


if __name__ == "__main__":
    main()
