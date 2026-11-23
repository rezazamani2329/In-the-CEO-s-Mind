"""CRSP monthly and daily stock files, with delisting returns.

    python -m src.data.wrds_crsp --start 2020-01-01 --end 2020-12-31
    python -m src.data.wrds_crsp --format siz --freq monthly      # legacy files

Two formats:
  ciz (default)  crsp.msf_v2 / crsp.dsf_v2, CRSP's current format. Delisting
                 returns are already folded into mthret / dlyret.
  siz (legacy)   crsp.msf / crsp.dsf plus msedelist / dsedelist. CRSP stopped
                 updating these at the end of 2024, so use them only for checks.

Daily data is large; keep the date range small or pass --permnos-from a file.
"""
from __future__ import annotations

import pandas as pd

from .common import (base_parser, connect, keep_existing, log, save, setup_logging, sql_date,
                     sql_list)

# CIZ: the usual common-stock screen (Tidy Finance / WRDS CIZ guide).
CIZ_SCREEN = ("sharetype = 'NS' and securitytype = 'EQTY' and securitysubtype = 'COM' "
              "and usincflg = 'Y' and issuertype in ('ACOR', 'CORP')")
CIZ = {
    "monthly": ("msf_v2", "mthcaldt",
                ["permno", "permco", "mthcaldt", "mthret", "mthretx", "mthprc", "mthvol", "shrout",
                 "mthcap", "primaryexch", "siccd", "ticker", "cusip", "conditionaltype",
                 "tradingstatusflg"]),
    "daily": ("dsf_v2", "dlycaldt",
              ["permno", "permco", "dlycaldt", "dlyret", "dlyretx", "dlyprc", "dlyvol", "shrout",
               "dlycap", "dlyopen", "dlyhigh", "dlylow", "primaryexch", "siccd", "ticker"]),
}
SIZ = {
    "monthly": ("msf", "msedelist", ["permno", "permco", "date", "ret", "retx", "prc", "vol",
                                     "shrout", "cfacpr", "cfacshr"]),
    "daily": ("dsf", "dsedelist", ["permno", "permco", "date", "ret", "retx", "prc", "vol",
                                   "shrout", "openprc", "askhi", "bidlo", "cfacpr", "cfacshr"]),
}


def permno_filter(path):
    if not path:
        return ""
    ids = pd.read_csv(path)["permno"].dropna().astype(int).unique().tolist()
    log.info("Restricting to %d permnos from %s", len(ids), path)
    return f" and permno in {sql_list(ids)}"


def pull_ciz(db, freq, start, end, extra):
    table, dcol, wanted = CIZ[freq]
    cols = keep_existing(db, "crsp", table, wanted)
    screen_cols = ["sharetype", "securitytype", "securitysubtype", "usincflg", "issuertype"]
    have = keep_existing(db, "crsp", table, screen_cols)
    screen = CIZ_SCREEN if len(have) == len(screen_cols) else "true"
    if screen == "true":
        log.warning("CIZ share screen columns missing; pulling all securities, screen later.")
    return db.raw_sql(f"select {', '.join(cols)} from crsp.{table} "
                      f"where {dcol} between {sql_date(start)} and {sql_date(end)} "
                      f"and {screen}{extra}", date_cols=[dcol])


def pull_siz(db, freq, start, end, extra):
    table, delist, wanted = SIZ[freq]
    cols = keep_existing(db, "crsp", table, wanted)
    df = db.raw_sql(f"select {', '.join('a.' + c for c in cols)}, b.shrcd, b.exchcd, b.siccd, b.ticker "
                    f"from crsp.{table} a join crsp.msenames b on a.permno = b.permno "
                    f"and a.date between b.namedt and b.nameendt "
                    f"where a.date between {sql_date(start)} and {sql_date(end)} "
                    f"and b.shrcd in (10, 11){extra.replace('permno', 'a.permno')}",
                    date_cols=["date"])
    dl = db.raw_sql(f"select permno, dlstdt, dlret, dlretx, dlstcd from crsp.{delist} "
                    f"where dlstdt between {sql_date(start)} and {sql_date(end)}{extra}",
                    date_cols=["dlstdt"])
    # Attach the delisting return to the last period of trading.
    if freq == "monthly":
        df["ym"] = df["date"].dt.to_period("M")
        dl["ym"] = dl["dlstdt"].dt.to_period("M")
        df = df.merge(dl, on=["permno", "ym"], how="left").drop(columns="ym")
    else:
        df = df.merge(dl.rename(columns={"dlstdt": "date"}), on=["permno", "date"], how="left")
    # Shumway-style fill for missing performance delistings (codes 500-599).
    perf = df["dlstcd"].between(500, 599) & df["dlret"].isna()
    df.loc[perf, "dlret"] = -0.30
    df["ret_adj"] = (1 + df["ret"].fillna(0)) * (1 + df["dlret"].fillna(0)) - 1
    df.loc[df["ret"].isna() & df["dlret"].isna(), "ret_adj"] = float("nan")
    return df


def main(argv=None):
    p = base_parser(__doc__.splitlines()[0])
    p.add_argument("--format", choices=["ciz", "siz"], default="ciz")
    p.add_argument("--freq", choices=["monthly", "daily", "both"], default="both")
    p.add_argument("--permnos-from", help="CSV with a 'permno' column to restrict the pull")
    a = p.parse_args(argv)
    setup_logging(a.verbose)
    extra = permno_filter(a.permnos_from)
    freqs = ["monthly", "daily"] if a.freq == "both" else [a.freq]
    db = connect(a.wrds_user)
    try:
        for f in freqs:
            df = (pull_ciz if a.format == "ciz" else pull_siz)(db, f, a.start, a.end, extra)
            save(df, f"crsp_{'m' if f == 'monthly' else 'd'}sf_{a.format}", a.out, a.start, a.end)
    finally:
        db.close()


if __name__ == "__main__":
    main()
