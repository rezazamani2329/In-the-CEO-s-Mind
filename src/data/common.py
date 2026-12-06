"""Shared helpers for the WRDS pulls.

Credentials: the `wrds` package reads ~/.pgpass (created the first time you
connect interactively). Nothing secret ever lives in this repo.
"""
from __future__ import annotations

import argparse
import logging
import numbers
import os
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw"

log = logging.getLogger("ceo_mind")


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )


def base_parser(description: str) -> argparse.ArgumentParser:
    """Common CLI: a small sample range by default so the first runs are cheap."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--start", default="2020-01-01", help="start date YYYY-MM-DD (default 2020-01-01)")
    p.add_argument("--end", default="2020-12-31", help="end date YYYY-MM-DD (default 2020-12-31)")
    p.add_argument("--wrds-user", default=os.environ.get("WRDS_USERNAME"),
                   help="WRDS username (or set WRDS_USERNAME)")
    p.add_argument("--out", default=str(RAW_DIR), help="output folder (default data/raw)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def sql_date(s: str) -> str:
    """Validate a date and return it as a SQL literal. Raises on bad input."""
    return "'" + pd.Timestamp(s).strftime("%Y-%m-%d") + "'"


def sql_list(values) -> str:
    """Format a list of ints or simple strings for an IN (...) clause."""
    out = []
    for v in values:
        if isinstance(v, numbers.Integral):
            out.append(str(int(v)))
        elif isinstance(v, numbers.Real) and float(v).is_integer():
            out.append(str(int(v)))
        else:
            s = str(v)
            if "'" in s:
                raise ValueError(f"unsafe value for SQL list: {s!r}")
            out.append(f"'{s}'")
    return "(" + ",".join(out) + ")" if out else "(NULL)"


def connect(wrds_user: str | None = None):
    import wrds  # imported here so --help works without the package

    log.info("Connecting to WRDS%s ...", f" as {wrds_user}" if wrds_user else "")
    log.info("If it asks, type your WRDS password, then approve the Duo push on your phone.")
    # connect_timeout stops a silent hang (e.g. a guest network that accepts the
    # TCP connection but never completes the handshake) and turns it into an error.
    connect_args = {"sslmode": "require", "application_name": "in-the-ceos-mind", "connect_timeout": 30}
    kwargs = {"wrds_connect_args": connect_args}
    if wrds_user:
        kwargs["wrds_username"] = wrds_user
    try:
        return wrds.Connection(**kwargs)
    except Exception as e:  # noqa: BLE001
        if "timeout" in str(e).lower():
            raise SystemExit(
                "Could not reach WRDS within 30 seconds. The network is probably blocking it: "
                "switch to eduroam or the Berkeley VPN and try again."
            ) from e
        raise


def table_columns(db, library: str, table: str) -> list[str] | None:
    """Column names of library.table, or None if it is missing or not readable."""
    try:
        desc = db.describe_table(library=library, table=table)
        return [c.lower() for c in desc["name"]]
    except Exception as e:  # noqa: BLE001  (WRDS raises several types)
        log.debug("describe_table %s.%s failed: %s", library, table, e)
        return None


def can_read(db, library: str, table: str) -> bool:
    """True if we can actually SELECT from the table (listing it is not enough)."""
    try:
        db.raw_sql(f"select * from {library}.{table} limit 1")
        return True
    except Exception as e:  # noqa: BLE001
        log.debug("select from %s.%s failed: %s", library, table, e)
        return False


def find_table(db, candidates: list[tuple[str, str]]) -> tuple[str, str] | None:
    """First (library, table) in `candidates` that exists and is readable."""
    for lib, tab in candidates:
        if table_columns(db, lib, tab) is not None and can_read(db, lib, tab):
            return lib, tab
    return None


def keep_existing(db, library: str, table: str, wanted: list[str]) -> list[str]:
    """Return the wanted columns that exist, and warn about any that do not.

    Column names were checked against the WRDS docs where possible, but this
    guard means a renamed or missing column gives a warning, not a crash.
    """
    cols = table_columns(db, library, table)
    if cols is None:
        raise RuntimeError(f"Table {library}.{table} not found or not accessible")
    missing = [c for c in wanted if c.lower() not in cols]
    if missing:
        log.warning("%s.%s: columns not found and skipped: %s", library, table, ", ".join(missing))
    return [c for c in wanted if c.lower() in cols]


def save(df: pd.DataFrame, name: str, out_dir: str | Path, start: str | None = None,
         end: str | None = None) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tag = f"_{pd.Timestamp(start):%Y%m%d}_{pd.Timestamp(end):%Y%m%d}" if start and end else ""
    path = out / f"{name}{tag}.parquet"
    df.to_parquet(path, index=False)
    try:  # Path.is_relative_to needs Python 3.9; this works on 3.7 too
        shown = path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        shown = path
    log.info("Saved %s rows x %s cols -> %s", f"{len(df):,}", df.shape[1], shown)
    return path
