"""Link tables: Compustat-CRSP (CCM) and I/B/E/S-CRSP.

    python -m src.data.wrds_links

The CIQ companyid -> gvkey link is pulled by wrds_check_and_transcripts.py.
Full tables are pulled (they are small); filter by date when merging.
"""
from __future__ import annotations

from .common import base_parser, connect, find_table, keep_existing, log, save, setup_logging

CCM = ["gvkey", "liid", "lpermno", "lpermco", "linktype", "linkprim", "linkdt", "linkenddt"]
IBCRSP = ["ticker", "permno", "ncusip", "sdate", "edate", "score"]


def main(argv=None):
    p = base_parser(__doc__.splitlines()[0])
    a = p.parse_args(argv)
    setup_logging(a.verbose)
    db = connect(a.wrds_user)
    try:
        cols = keep_existing(db, "crsp", "ccmxpf_lnkhist", CCM)
        ccm = db.raw_sql(f"select {', '.join(cols)} from crsp.ccmxpf_lnkhist "
                         "where linktype in ('LU', 'LC') and linkprim in ('P', 'C')",
                         date_cols=["linkdt", "linkenddt"])
        save(ccm, "link_ccm", a.out)

        t = find_table(db, [("wrdsapps_link_crsp_ibes", "ibcrsphist"), ("wrdsapps", "ibcrsphist")])
        if t:
            cols = keep_existing(db, t[0], t[1], IBCRSP)
            # score 1-5; 1 is the best match. Keep all, filter later (usually score <= 2).
            save(db.raw_sql(f"select {', '.join(cols)} from {t[0]}.{t[1]}",
                            date_cols=["sdate", "edate"]), "link_ibes_crsp", a.out)
        else:
            log.warning("ibcrsphist not readable in wrdsapps_link_crsp_ibes or wrdsapps.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
