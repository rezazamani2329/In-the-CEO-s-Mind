"""Step 1: check WRDS access, then pull Capital IQ earnings call transcripts.

Run this first. Every design in the project depends on transcripts, so the
script prints a clear report of what your subscription can read before it
pulls anything.

    python -m src.data.wrds_check_and_transcripts --check-only
    python -m src.data.wrds_check_and_transcripts --start 2020-01-01 --end 2020-03-31
    python -m src.data.wrds_check_and_transcripts --start 2020-01-01 --end 2020-03-31 --with-text

Outputs (data/raw/, git-ignored):
    ciq_transcript_detail_<range>.parquet   one row per transcript (event, date, firm, version)
    ciq_transcript_speakers_<range>.parquet one row per component, with speaker type
    ciq_transcript_text_<range>.parquet     component text (only with --with-text)
    ciq_gvkey_link.parquet                  CIQ companyid -> Compustat gvkey
"""
from __future__ import annotations

import pandas as pd

from .common import (base_parser, can_read, connect, find_table, keep_existing, log,
                     save, setup_logging, sql_date, sql_list, table_columns)

# Capital IQ key development event type for earnings calls.
EARNINGS_CALL_EVENT_TYPE = 48

# Where each table may live. WRDS has moved CIQ tables between libraries over
# time, so we try each location in order and use the first that is readable.
TRANSCRIPT_LIBS = ["ciq_transcripts", "ciq"]
DETAIL = [(lib, "wrds_transcript_detail") for lib in TRANSCRIPT_LIBS]
PERSON = [(lib, "wrds_transcript_person") for lib in TRANSCRIPT_LIBS]
COMPONENT = [(lib, "ciqtranscriptcomponent") for lib in TRANSCRIPT_LIBS]
GVKEY_LINK = [("ciq", "wrds_gvkey"), ("ciq_common", "wrds_gvkey"), ("ciq_transcripts", "wrds_gvkey")]

# Libraries the rest of the pipeline needs, with one table each to test reads.
OTHER_CHECKS = {
    "Compustat quarterly": [("comp", "fundq")],
    "Compustat annual": [("comp", "funda")],
    "CRSP monthly (CIZ, current)": [("crsp", "msf_v2")],
    "CRSP daily (CIZ, current)": [("crsp", "dsf_v2")],
    "CRSP monthly (legacy SIZ)": [("crsp", "msf")],
    "CRSP daily (legacy SIZ)": [("crsp", "dsf")],
    "CRSP-Compustat link (CCM)": [("crsp", "ccmxpf_lnkhist")],
    "I/B/E/S summary EPS": [("ibes", "statsum_epsus")],
    "I/B/E/S actuals": [("ibes", "act_epsus")],
    "I/B/E/S guidance": [("ibes", "det_guidance")],
    "I/B/E/S-CRSP link": [("wrdsapps_link_crsp_ibes", "ibcrsphist"), ("wrdsapps", "ibcrsphist")],
    "ExecuComp (optional)": [("execcomp", "anncomp"), ("comp_execucomp", "anncomp")],
}

DETAIL_COLS = [
    "transcriptid", "keydevid", "companyid", "companyname", "headline",
    "mostimportantdateutc", "mostimportanttimeutc",
    "keydeveventtypeid", "keydeveventtypename",
    "transcriptcollectiontypeid", "transcriptcollectiontypename",
    "transcriptpresentationtypeid", "transcriptpresentationtypename",
    "transcriptcreationdate_utc", "transcriptcreationtime_utc", "audiolengthsec",
]
PERSON_COLS = [
    "transcriptid", "transcriptcomponentid", "componentorder",
    "transcriptcomponenttypeid", "transcriptcomponenttypename",
    "transcriptpersonid", "transcriptpersonname", "proid", "companyofperson",
    "speakertypeid", "speakertypename",
]


def access_report(db) -> dict:
    """Print what this account can read and return the transcript tables found."""
    libs = set(db.list_libraries())
    print("\n=== WRDS access report ===")
    print(f"Libraries visible to this account: {len(libs)}")
    for lib in TRANSCRIPT_LIBS + ["ciq_common"]:
        print(f"  library {lib:<18} {'visible' if lib in libs else 'NOT visible'}")
    if "ciq_transcripts" in libs:
        tabs = db.list_tables(library="ciq_transcripts")
        print(f"  ciq_transcripts tables ({len(tabs)}): {', '.join(sorted(tabs))}")

    found = {"detail": find_table(db, DETAIL), "person": find_table(db, PERSON),
             "component": find_table(db, COMPONENT), "gvkey": find_table(db, GVKEY_LINK)}
    print("\nCapital IQ Transcripts (the gating item):")
    for k, v in found.items():
        print(f"  {k:<10} {'OK  ' + '.'.join(v) if v else 'MISSING'}")

    if found["detail"]:
        lib, tab = found["detail"]
        cov = db.raw_sql(f"""
            select min(mostimportantdateutc) as first_call, max(mostimportantdateutc) as last_call,
                   count(distinct transcriptid) as n_transcripts, count(distinct companyid) as n_firms
            from {lib}.{tab} where keydeveventtypeid = {EARNINGS_CALL_EVENT_TYPE}""")
        r = cov.iloc[0]
        print(f"  earnings calls: {int(r.n_transcripts):,} transcripts, {int(r.n_firms):,} firms, "
              f"{r.first_call} to {r.last_call}")

    print("\nOther data the design needs:")
    for name, cands in OTHER_CHECKS.items():
        hit = find_table(db, cands)
        print(f"  {name:<30} {'OK  ' + '.'.join(hit) if hit else 'not readable'}")

    ok = all(found[k] for k in ("detail", "person", "component"))
    print("\nVERDICT:", "transcripts are available, the design can go ahead." if ok else
          "transcripts are NOT fully readable. Ask Berkeley's WRDS rep about Capital IQ "
          "Transcripts before doing anything else.")
    print("==========================\n")
    return found


def pull_details(db, table, start, end) -> pd.DataFrame:
    lib, tab = table
    cols = keep_existing(db, lib, tab, DETAIL_COLS)
    df = db.raw_sql(f"""
        select {', '.join(cols)} from {lib}.{tab}
        where keydeveventtypeid = {EARNINGS_CALL_EVENT_TYPE}
          and mostimportantdateutc between {sql_date(start)} and {sql_date(end)}""",
        date_cols=["mostimportantdateutc"])
    log.info("Transcript versions in range: %s", f"{len(df):,}")
    return df


def latest_version(df: pd.DataFrame) -> pd.DataFrame:
    """One transcript per call (keydevid): prefer edited/proofed over preliminary, then newest.

    CIQ often stores several versions of the same call. Collection type names
    vary, so we rank by creation time within the most complete type available.
    Check the counts printed below on the first run.
    """
    if "transcriptcollectiontypename" in df:
        log.info("Collection types:\n%s", df["transcriptcollectiontypename"].value_counts().to_string())
    order = [c for c in ("transcriptcreationdate_utc", "transcriptcreationtime_utc", "transcriptid")
             if c in df]
    pref = {"Edited Copy": 0, "Proofed Copy": 1, "Audited Copy": 1, "Spellchecked Copy": 2}
    d = df.copy()
    d["_rank"] = d.get("transcriptcollectiontypename", pd.Series(index=d.index)).map(pref).fillna(9)
    d = d.sort_values(["keydevid", "_rank"] + order, ascending=[True, True] + [False] * len(order))
    d = d.drop_duplicates("keydevid").drop(columns="_rank")
    log.info("Calls after keeping one version each: %s", f"{len(d):,}")
    return d


def in_chunks(ids, n=2000):
    ids = list(ids)
    for i in range(0, len(ids), n):
        yield ids[i:i + n]


def pull_speakers(db, table, transcript_ids) -> pd.DataFrame:
    lib, tab = table
    cols = keep_existing(db, lib, tab, PERSON_COLS)
    parts = [db.raw_sql(f"select {', '.join(cols)} from {lib}.{tab} "
                        f"where transcriptid in {sql_list(chunk)}")
             for chunk in in_chunks(transcript_ids)]
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cols)
    if "speakertypename" in df:
        log.info("Speaker types:\n%s", df["speakertypename"].value_counts().to_string())
    return df


def pull_text(db, table, transcript_ids) -> pd.DataFrame:
    lib, tab = table
    cols = keep_existing(db, lib, tab, ["transcriptcomponentid", "transcriptid", "componentorder",
                                        "transcriptcomponenttypeid", "transcriptpersonid",
                                        "componenttext"])
    parts = []
    for i, chunk in enumerate(in_chunks(transcript_ids, 500)):
        log.info("  text chunk %d (%d transcripts)", i + 1, len(chunk))
        parts.append(db.raw_sql(f"select {', '.join(cols)} from {lib}.{tab} "
                                f"where transcriptid in {sql_list(chunk)}"))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cols)


def pull_gvkey_link(db, table) -> pd.DataFrame:
    lib, tab = table
    cols = table_columns(db, lib, tab)
    log.info("%s.%s columns: %s", lib, tab, cols)
    return db.raw_sql(f"select * from {lib}.{tab}")


def main(argv=None):
    p = base_parser(__doc__.splitlines()[0])
    p.add_argument("--check-only", action="store_true", help="print the access report and stop")
    p.add_argument("--with-text", action="store_true",
                   help="also pull component text (large: about 50-100 KB per call)")
    p.add_argument("--all-versions", action="store_true",
                   help="keep every transcript version instead of one per call")
    a = p.parse_args(argv)
    setup_logging(a.verbose)

    db = connect(a.wrds_user)
    try:
        found = access_report(db)
        if a.check_only:
            return
        if not found["detail"]:
            raise SystemExit("No readable transcript detail table, so nothing to pull.")

        det = pull_details(db, found["detail"], a.start, a.end)
        if not a.all_versions:
            det = latest_version(det)
        if found["gvkey"]:
            link = pull_gvkey_link(db, found["gvkey"])
            save(link, "ciq_gvkey_link", a.out)
        save(det, "ciq_transcript_detail", a.out, a.start, a.end)

        ids = det["transcriptid"].dropna().astype("int64").unique()
        if found["person"]:
            save(pull_speakers(db, found["person"], ids), "ciq_transcript_speakers", a.out, a.start, a.end)
        if a.with_text and found["component"]:
            save(pull_text(db, found["component"], ids), "ciq_transcript_text", a.out, a.start, a.end)
    finally:
        db.close()


if __name__ == "__main__":
    main()
