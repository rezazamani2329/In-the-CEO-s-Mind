"""Pull the full sample: every WRDS dataset the project uses, 2004 to today.

    export WRDS_USERNAME=smarajit_pc        # your WRDS username, not your Mac's
    python -m src.data.pull_all              # everything (about 15-20 hours, mostly transcript text)
    python -m src.data.pull_all --dry-run    # print the steps without running them
    python -m src.data.pull_all --only transcripts --first-year 2020 --last-year 2020

Each step runs as its own process, so memory is freed between steps. Transcript
text and CRSP daily are pulled one year at a time: the whole transcript text
(about 20 GB) would not fit in memory in one go. A step whose output file is
already in data/raw/ is skipped, so you can stop the run and start it again
and it picks up where it left off. A failed step is logged and the run moves
on; the summary at the end lists what failed so you can rerun just that.

Timings measured on 2026-12-06: about 0.11-0.15 s per transcript for text,
so roughly 55-75 minutes per recent year of calls (about 30k calls).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from .common import RAW_DIR

STEPS = ["links", "compustat", "crsp_monthly", "ibes", "crsp_daily", "transcripts"]


def year_range(y: int) -> tuple[str, str]:
    return f"{y}-01-01", f"{y}-12-31"


def tag(start: str, end: str) -> str:
    return f"_{start.replace('-', '')}_{end.replace('-', '')}"


def plan(a) -> list[tuple[str, list[str], Path | None]]:
    """(label, module args, output file that marks the step as done)."""
    out = Path(a.out)
    years = range(a.first_year, a.last_year + 1)
    # Fundamentals and returns start earlier so lagged and pre-call variables exist.
    f_start, end = f"{a.first_year - a.lag_years}-01-01", f"{a.last_year}-12-31"
    t = tag(f_start, end)
    jobs = []
    if "links" in a.only:
        jobs.append(("links", ["src.data.wrds_links"], out / "link_ccm.parquet"))
    if "compustat" in a.only:
        jobs.append(("compustat", ["src.data.wrds_compustat", "--start", f_start, "--end", end],
                     out / f"comp_fundq{t}.parquet"))
    if "crsp_monthly" in a.only:
        jobs.append(("crsp monthly", ["src.data.wrds_crsp", "--freq", "monthly", "--start", f_start, "--end", end],
                     out / f"crsp_msf_ciz{t}.parquet"))
    if "ibes" in a.only:
        jobs.append(("ibes", ["src.data.wrds_ibes", "--start", f_start, "--end", end],
                     out / f"ibes_statsum_eps{t}.parquet"))
    if "crsp_daily" in a.only:
        for y in range(a.first_year - a.lag_years, a.last_year + 1):
            s, e = year_range(y)
            jobs.append((f"crsp daily {y}", ["src.data.wrds_crsp", "--freq", "daily", "--start", s, "--end", e],
                         out / f"crsp_dsf_ciz{tag(s, e)}.parquet"))
    if "transcripts" in a.only:
        for y in years:
            s, e = year_range(y)
            jobs.append((f"transcripts {y}", ["src.data.wrds_check_and_transcripts", "--with-text",
                                              "--start", s, "--end", e],
                         out / f"ciq_transcript_text{tag(s, e)}.parquet"))
    return jobs


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--first-year", type=int, default=2004, help="first year of calls (default 2004)")
    p.add_argument("--last-year", type=int, default=date.today().year)
    p.add_argument("--lag-years", type=int, default=2,
                   help="years of fundamentals/returns before the first call year (default 2)")
    p.add_argument("--only", nargs="+", choices=STEPS, default=STEPS, help="run only these steps")
    p.add_argument("--wrds-user", default=os.environ.get("WRDS_USERNAME"))
    p.add_argument("--out", default=str(RAW_DIR))
    p.add_argument("--force", action="store_true", help="rerun steps whose output already exists")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)

    if not a.wrds_user and not a.dry_run:
        raise SystemExit("Set WRDS_USERNAME (or pass --wrds-user). Without it the pulls wait "
                         "at a hidden password prompt and look frozen.")

    jobs = plan(a)
    done, skipped, failed = [], [], []
    t0 = time.time()
    for i, (label, args, marker) in enumerate(jobs, 1):
        if marker and marker.exists() and not a.force:
            skipped.append(label)
            print(f"[{i}/{len(jobs)}] {label}: already pulled, skipping")
            continue
        cmd = [sys.executable, "-m", *args, "--out", a.out]
        if a.wrds_user:
            cmd += ["--wrds-user", a.wrds_user]
        print(f"[{i}/{len(jobs)}] {label}: {' '.join(cmd[1:])}", flush=True)
        if a.dry_run:
            continue
        t = time.time()
        rc = subprocess.call(cmd, stdin=subprocess.DEVNULL)
        mins = (time.time() - t) / 60
        if rc == 0:
            done.append(label)
            print(f"    done in {mins:.1f} min (total {(time.time() - t0) / 3600:.1f} h)", flush=True)
        else:
            failed.append(label)
            print(f"    FAILED (exit {rc}) after {mins:.1f} min; moving on", flush=True)

    print(f"\nDone: {len(done)}  Skipped (already there): {len(skipped)}  Failed: {len(failed)}")
    if failed:
        print("Failed steps, rerun the same command to retry only these:\n  " + "\n  ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
