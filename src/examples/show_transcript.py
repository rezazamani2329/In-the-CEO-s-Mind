"""Print one earnings call from the raw CIQ parquet files, speaker by speaker.

Examples (run from the repo root):
    .venv/bin/python -m src.examples.show_transcript                       # Apple, Q1 FY2020 call (2020-01-28)
    .venv/bin/python -m src.examples.show_transcript --company "Teladoc"    # first 2020 call whose name matches
    .venv/bin/python -m src.examples.show_transcript --transcript-id 1964661
    .venv/bin/python -m src.examples.show_transcript --out call.txt         # save somewhere else (default data/examples/transcript_<id>.txt)
"""
from __future__ import annotations

import argparse
import textwrap
from pathlib import Path

import pandas as pd

from src.data.common import REPO_ROOT, RAW_DIR

TAG = "20200101_20201231"


def load_call(transcriptid: int | None, company: str) -> tuple[pd.Series, pd.DataFrame]:
    detail = pd.read_parquet(RAW_DIR / f"ciq_transcript_detail_{TAG}.parquet")
    if transcriptid is None:
        hits = detail[detail["companyname"].str.contains(company, case=False, na=False)]
        if hits.empty:
            raise SystemExit(f"No 2020 call found for company matching {company!r}")
        meta = hits.sort_values("mostimportantdateutc").iloc[0]
        transcriptid = int(meta["transcriptid"])
    else:
        meta = detail.loc[detail["transcriptid"] == transcriptid].iloc[0]

    flt = [("transcriptid", "==", transcriptid)]
    text = pd.read_parquet(RAW_DIR / f"ciq_transcript_text_{TAG}.parquet", filters=flt,
                           columns=["transcriptcomponentid", "componentorder", "componenttext"])
    spk = pd.read_parquet(RAW_DIR / f"ciq_transcript_speakers_{TAG}.parquet", filters=flt,
                          columns=["transcriptcomponentid", "transcriptcomponenttypename",
                                   "transcriptpersonname", "speakertypename", "companyofperson"])
    call = text.merge(spk, on="transcriptcomponentid", how="left").sort_values("componentorder")
    return meta, call


def format_call(meta: pd.Series, call: pd.DataFrame) -> str:
    lines = [
        "=" * 80,
        f"{meta['companyname']}  |  {pd.Timestamp(meta['mostimportantdateutc']).date()}",
        f"{meta['headline']}",
        f"transcriptid {int(meta['transcriptid'])}  |  {meta['transcriptcollectiontypename']}  |  "
        f"{len(call)} components",
        "=" * 80,
    ]
    for r in call.itertuples():
        who = r.transcriptpersonname or "Unknown"
        role = " / ".join(str(x) for x in (r.speakertypename, r.companyofperson) if pd.notna(x) and x)
        lines.append(f"\n{who}" + (f" ({role})" if role else "") + f" [{r.transcriptcomponenttypename}]:")
        for para in str(r.componenttext).splitlines():
            lines.append(textwrap.fill(para, 100) if para.strip() else "")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--transcript-id", type=int)
    p.add_argument("--company", default="Apple Inc.")
    p.add_argument("--out", help="text file to write (default data/examples/transcript_<id>.txt)")
    a = p.parse_args()
    meta, call = load_call(a.transcript_id, a.company)
    out = format_call(meta, call)
    print(out)
    path = Path(a.out) if a.out else REPO_ROOT / "data" / "examples" / f"transcript_{int(meta['transcriptid'])}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(out + "\n")
    print(f"\nSaved -> {path}")


if __name__ == "__main__":
    main()
