"""Compustat quarterly (fundq) plus the annual (funda) items the design needs.

    python -m src.data.wrds_compustat --start 2020-01-01 --end 2020-12-31

Standard screens: indfmt='INDL', datafmt='STD', popsrc='D', consol='C'.
Items ending in 'y' in fundq (capxy, dvy, ...) are fiscal year-to-date: take
first differences within gvkey-fiscal year to get quarterly flows.
"""
from __future__ import annotations

from .common import base_parser, connect, keep_existing, save, setup_logging, sql_date

SCREEN = "indfmt = 'INDL' and datafmt = 'STD' and popsrc = 'D' and consol = 'C'"

FUNDQ_COLS = [
    # identifiers and timing (rdq = report date, usually the call date)
    "gvkey", "datadate", "fyearq", "fqtr", "fyr", "rdq", "tic", "cusip", "conm", "curcdq",
    # size and income (sales, margins, earnings)
    "atq", "saleq", "revtq", "cogsq", "xsgaq", "xrdq", "oiadpq", "oibdpq", "ibq", "niq",
    "epspxq", "epsfxq", "txtq", "dpq",
    # balance sheet (inventory, debt, cash, equity)
    "invtq", "rectq", "ppentq", "cheq", "dlttq", "dlcq", "ltq", "ceqq", "seqq", "actq", "lctq",
    "cshoq", "prccq",
    # year-to-date flows (capex, payouts, cash flow, acquisitions)
    "capxy", "dvy", "dvpsxq", "prstkcy", "sstky", "oancfy", "aqcy", "dltisy", "dltry",
]

FUNDA_COLS = [
    "gvkey", "datadate", "fyear", "fyr", "tic", "conm",
    "at", "sale", "emp", "capx", "xrd", "dv", "dvc", "prstkc", "oancf", "aqc",
    "ppent", "invt", "dltt", "dlc", "ceq", "csho", "prcc_f", "sich", "naicsh",
]


def pull(db, table, wanted, date_col, start, end):
    cols = keep_existing(db, "comp", table, wanted)
    return db.raw_sql(
        f"select {', '.join(cols)} from comp.{table} "
        f"where {SCREEN} and {date_col} between {sql_date(start)} and {sql_date(end)}",
        date_cols=[c for c in ("datadate", "rdq") if c in cols])


def main(argv=None):
    p = base_parser(__doc__.splitlines()[0])
    p.add_argument("--skip-annual", action="store_true")
    a = p.parse_args(argv)
    setup_logging(a.verbose)
    db = connect(a.wrds_user)
    try:
        save(pull(db, "fundq", FUNDQ_COLS, "datadate", a.start, a.end), "comp_fundq", a.out, a.start, a.end)
        if not a.skip_annual:
            save(pull(db, "funda", FUNDA_COLS, "datadate", a.start, a.end), "comp_funda", a.out, a.start, a.end)
        # Header info (industry, state) changes rarely; pull it whole.
        cols = keep_existing(db, "comp", "company", ["gvkey", "conm", "sic", "naics", "gsector",
                                                     "gind", "state", "loc", "ipodate"])
        save(db.raw_sql(f"select {', '.join(cols)} from comp.company"), "comp_company", a.out)
    finally:
        db.close()


if __name__ == "__main__":
    main()
