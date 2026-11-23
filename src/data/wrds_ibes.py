"""I/B/E/S: EPS consensus, actuals, surprises and company guidance (US files).

    python -m src.data.wrds_ibes --start 2020-01-01 --end 2020-12-31

Tables: ibes.statsum_epsus (consensus by statistical period), ibes.act_epsus
(actuals with announcement date and time), ibes.surpsum (surprise summary),
ibes.det_guidance (management guidance; column names flagged in the README).
"""
from __future__ import annotations

from .common import base_parser, connect, find_table, keep_existing, log, save, setup_logging, sql_date

# fpi: 1 = FY1, 2 = FY2, 6 = next quarter, 7 = quarter after.
FPI = "('1', '2', '6', '7')"

STATSUM = ["ticker", "cusip", "oftic", "cname", "statpers", "measure", "fiscalp", "fpi",
           "fpedats", "numest", "numup", "numdown", "meanest", "medest", "stdev", "highest",
           "lowest", "actual", "anndats_act", "anntims_act", "usfirm", "curcode"]
ACTUALS = ["ticker", "cusip", "oftic", "cname", "measure", "pdicity", "pends", "anndats",
           "anntims", "actdats", "value", "curr_act", "usfirm"]
SURPRISE = ["ticker", "oftic", "measure", "fiscalp", "pyear", "pmon", "anndats", "actual",
            "surpmean", "surpstdev", "suescore", "usfirm"]
GUIDANCE = ["ticker", "cusip", "oftic", "cname", "measure", "pdicity", "prd_yr", "prd_mon",
            "eefymo", "anndats", "anntims", "actdats", "val_1", "val_2", "mean_at_date",
            "range_desc", "diff_code", "guidance_code", "curr", "units"]


def q(db, lib, tab, wanted, where, date_cols):
    cols = keep_existing(db, lib, tab, wanted)
    return db.raw_sql(f"select {', '.join(cols)} from {lib}.{tab} where {where}",
                      date_cols=[c for c in date_cols if c in cols])


def main(argv=None):
    p = base_parser(__doc__.splitlines()[0])
    a = p.parse_args(argv)
    setup_logging(a.verbose)
    s, e = sql_date(a.start), sql_date(a.end)
    db = connect(a.wrds_user)
    try:
        save(q(db, "ibes", "statsum_epsus", STATSUM,
               f"measure = 'EPS' and fpi in {FPI} and statpers between {s} and {e}",
               ["statpers", "fpedats", "anndats_act"]), "ibes_statsum_eps", a.out, a.start, a.end)
        save(q(db, "ibes", "act_epsus", ACTUALS,
               f"measure = 'EPS' and anndats between {s} and {e}",
               ["pends", "anndats", "actdats"]), "ibes_actuals_eps", a.out, a.start, a.end)
        save(q(db, "ibes", "surpsum", SURPRISE,
               f"measure = 'EPS' and anndats between {s} and {e}",
               ["anndats"]), "ibes_surprise_eps", a.out, a.start, a.end)
        g = find_table(db, [("ibes", "det_guidance"), ("ibes_guidance", "det_guidance")])
        if g:
            # All measures (EPS, SAL, CPX, ...): guidance on sales and capex is useful too.
            save(q(db, g[0], g[1], GUIDANCE, f"anndats between {s} and {e}",
                   ["anndats", "actdats"]), "ibes_guidance", a.out, a.start, a.end)
        else:
            log.warning("I/B/E/S guidance table not readable; skipped.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
