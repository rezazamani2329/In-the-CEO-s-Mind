"""Build the LLM pilot sample: a panel of US manufacturing firms, 2019-2023.

    python -m src.data.build_pilot                     # 100 firms, 300 paragraphs to label
    python -m src.data.build_pilot --firms 50 --label-items 200

Needs data/processed/calls.parquet (python -m src.data.build_calls) and, in
data/raw, comp_company.parquet plus the transcript speakers and text files for
2019-2023. Writes to data/processed/pilot/ (git-ignored):

    pilot_calls.parquet    the calls, with every link from calls.parquet and the SIC code
    pilot_turns.parquet    one row per speaker turn, with its text: the input for Stage 1
    transcripts/           one readable .txt file per call
    labeling_sheet.csv     executive paragraphs to hand-label, firm and date hidden
    labeling_key.csv       which call each item in the sheet comes from
    labeling_guide.md      the labels and what they mean

Sample (per the design map: one industry, 2019-2023, about 2,000 calls): US
manufacturing firms (Compustat SIC 2000-3999) whose stock is in our CRSP file (ordinary
common shares, so no ADRs) and with a Compustat quarter on their calls, and a call in at least --min-quarters of the 20 quarters.
--firms of them are drawn at random (fixed --seed), and all their calls kept, so
the pilot is a panel: the index can be followed within a firm over time
(Q2 2020, the 2021-22 supply story). Pre-recorded duplicates and calls that
share a firm-quarter with another call are dropped.

Labeling sheet: paragraphs of at least 30 words spoken by executives, in the
prepared remarks or in answers, at most 2 per call, drawn at random. The design
map's Stage 2 classifies each quote without the firm name or date, so the sheet
hides both; labeling_key.csv maps items back to calls. Speaker titles (CEO vs
CFO) are not in our CIQ pull, so the sheet gives the speaker type only.
"""
from __future__ import annotations

import argparse
import re
import textwrap
from pathlib import Path

import numpy as np
import pandas as pd

from .build_calls import PROCESSED_DIR, file_year
from .common import RAW_DIR, log, setup_logging

YEARS = range(2019, 2024)
LABEL_COLUMNS = ["has_reason", "outcome", "direction", "source", "persistence", "locus",
                 "controllable", "notes"]

GUIDE = """# Labeling guide (pilot)

Each row of labeling_sheet.csv is one paragraph an executive said on an earnings call.
The firm and date are hidden on purpose: label only what the paragraph says.
Fill one value per column from the lists below. Leave a column empty if it does not apply.

| Column | Values | Meaning |
|---|---|---|
| has_reason | yes, no | Does the paragraph give a reason for a change in results or outlook? If no, leave the rest empty. |
| outcome | revenue, gross_margin, opex, eps, guidance, other | What the reason explains. |
| direction | helps, hurts | Did it help or hurt that outcome? |
| source | demand, supply_cost, pricing_power, other | Demand: customers buying more or less. Supply/cost: input costs, supply chain, capacity. Pricing power: the firm's ability to raise prices. |
| persistence | temporary, persistent, unclear | Does management present it as a one-off or as lasting? |
| locus | firm, industry, macro | Firm: strategy, execution, products. Industry: the sector as a whole. Macro: the economy, rates, FX, weather, policy. |
| controllable | yes, no | Is it within management's control? |
| notes | free text | Anything unclear, or a second reason in the same paragraph. |

If a paragraph gives several reasons, label the main one and note the others.
Two people should label the same rows independently, so agreement can be measured.
"""


def pick_firms(calls: pd.DataFrame, n_firms: int, min_quarters: int, seed: int) -> pd.DataFrame:
    c = calls[calls["call_year"].isin(YEARS) & calls["permno"].notna() & calls["datadate"].notna()
              & ~calls["prerecorded"] & (calls["n_calls_same_quarter"] == 1)
              & (calls["n_p2p61"] > 0)]  # stock is in our CRSP file: US common shares, no ADRs
    c = c[c["sic"].between(2000, 3999)]
    quarters = c.groupby("gvkey")["datadate"].nunique()
    eligible = quarters[quarters >= min_quarters].index.sort_values()
    log.info("US manufacturing firms with calls in >= %d quarters: %s", min_quarters, f"{len(eligible):,}")
    if len(eligible) < n_firms:
        raise SystemExit(f"Only {len(eligible)} firms qualify; lower --firms or --min-quarters.")
    rng = np.random.RandomState(seed)
    chosen = rng.choice(np.asarray(eligible), size=n_firms, replace=False)
    return c[c["gvkey"].isin(chosen)].sort_values(["gvkey", "call_date"]).reset_index(drop=True)


def load_turns(raw: Path, ids_by_year: dict) -> pd.DataFrame:
    parts = []
    for kind in ("speakers", "text"):
        frames = []
        for f in sorted(raw.glob(f"ciq_transcript_{kind}_*.parquet")):
            ids = ids_by_year.get(file_year(f))
            if ids:
                frames.append(pd.read_parquet(f, filters=[("transcriptid", "in", ids)]))
        if not frames:
            raise SystemExit(f"No ciq_transcript_{kind} files for {min(YEARS)}-{max(YEARS)} in {raw}.")
        parts.append(pd.concat(frames, ignore_index=True))
    spk, txt = parts
    keep = ["transcriptcomponentid", "transcriptcomponenttypename", "transcriptpersonname",
            "speakertypename", "companyofperson", "proid"]
    turns = txt.merge(spk[[c for c in keep if c in spk.columns]], on="transcriptcomponentid", how="left")
    return turns.sort_values(["transcriptid", "componentorder"]).reset_index(drop=True)


def write_transcripts(calls: pd.DataFrame, turns: pd.DataFrame, out: Path) -> None:
    by_call = dict(tuple(turns.groupby("transcriptid")))
    for r in calls.itertuples():
        t = by_call.get(r.transcriptid)
        if t is None:
            continue
        lines = ["=" * 80, f"{r.companyname}  |  {r.call_date:%Y-%m-%d}", str(r.headline),
                 f"transcriptid {int(r.transcriptid)}  |  gvkey {r.gvkey}  |  fiscal quarter "
                 f"{int(r.fyearq)}Q{int(r.fqtr)}", "=" * 80]
        for s in t.itertuples():
            who = s.transcriptpersonname if isinstance(s.transcriptpersonname, str) else "Unknown"
            role = " / ".join(x for x in (s.speakertypename, s.companyofperson) if isinstance(x, str) and x)
            lines.append(f"\n{who}" + (f" ({role})" if role else "") + f" [{s.transcriptcomponenttypename}]:")
            for para in str(s.componenttext).splitlines():
                lines.append(textwrap.fill(para, 100) if para.strip() else "")
        name = re.sub(r"[^A-Za-z0-9]+", "_", str(r.companyname)).strip("_")[:40]
        folder = out / str(r.call_year)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{r.call_date:%Y%m%d}_{name}_{int(r.transcriptid)}.txt").write_text(
            "\n".join(lines), encoding="utf-8")


def labeling_items(calls: pd.DataFrame, turns: pd.DataFrame, n_items: int, seed: int):
    ex = turns[(turns["speakertypename"] == "Executives")
               & turns["transcriptcomponenttypename"].isin(["Presenter Speech", "Answer"])]
    rows = []
    for r in ex.itertuples():
        for i, para in enumerate(re.split(r"\n\s*\n|\r\n|\n", str(r.componenttext))):
            para = " ".join(para.split())
            if len(para.split()) >= 30:
                rows.append((r.transcriptid, r.transcriptcomponentid, i,
                             "prepared remarks" if r.transcriptcomponenttypename == "Presenter Speech" else "Q&A answer",
                             para))
    p = pd.DataFrame(rows, columns=["transcriptid", "transcriptcomponentid", "paragraph", "section", "text"])
    log.info("Executive paragraphs of 30+ words in the pilot: %s", f"{len(p):,}")
    p = p.sample(frac=1, random_state=seed).groupby("transcriptid").head(2)  # at most 2 per call
    p = p.sample(n=min(n_items, len(p)), random_state=seed).reset_index(drop=True)
    p.insert(0, "item_id", [f"P{i + 1:04d}" for i in range(len(p))])

    sheet = p[["item_id", "section", "text"]].copy()
    for c in LABEL_COLUMNS:
        sheet[c] = ""
    key = p[["item_id", "transcriptid", "transcriptcomponentid", "paragraph"]].merge(
        calls[["transcriptid", "companyname", "gvkey", "call_date", "fyearq", "fqtr"]], on="transcriptid")
    for c in ("transcriptid", "transcriptcomponentid", "fyearq", "fqtr"):
        key[c] = key[c].astype("int64")  # whole numbers in the CSV, not 2023.0
    return sheet, key


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--firms", type=int, default=100, help="firms in the panel (default 100)")
    p.add_argument("--min-quarters", type=int, default=18,
                   help="a firm needs calls in at least this many of the 20 quarters (default 18)")
    p.add_argument("--label-items", type=int, default=300, help="paragraphs in the labeling sheet")
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--raw", default=str(RAW_DIR))
    p.add_argument("--out", default=str(PROCESSED_DIR / "pilot"))
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    setup_logging(a.verbose)
    raw, out = Path(a.raw), Path(a.out)

    calls = pd.read_parquet(PROCESSED_DIR / "calls.parquet")
    co = pd.read_parquet(raw / "comp_company.parquet", columns=["gvkey", "sic"])
    co["sic"] = pd.to_numeric(co["sic"], errors="coerce")
    calls = calls.merge(co, on="gvkey", how="left")

    pilot = pick_firms(calls, a.firms, a.min_quarters, a.seed)
    ids_by_year = {y: g["transcriptid"].astype("int64").tolist() for y, g in pilot.groupby("call_year")}
    turns = load_turns(raw, ids_by_year)
    missing = set(pilot["transcriptid"].astype("int64")) - set(turns["transcriptid"].astype("int64"))
    if missing:
        log.warning("%d pilot calls have no text in data/raw and are left out.", len(missing))
        pilot = pilot[~pilot["transcriptid"].astype("int64").isin(missing)]

    out.mkdir(parents=True, exist_ok=True)
    pilot.to_parquet(out / "pilot_calls.parquet", index=False)
    turns.to_parquet(out / "pilot_turns.parquet", index=False)
    write_transcripts(pilot, turns, out / "transcripts")
    sheet, key = labeling_items(pilot, turns, a.label_items, a.seed)
    sheet.to_csv(out / "labeling_sheet.csv", index=False, encoding="utf-8-sig")  # BOM so Excel reads it right
    key.to_csv(out / "labeling_key.csv", index=False, encoding="utf-8-sig")
    (out / "labeling_guide.md").write_text(GUIDE, encoding="utf-8")

    words = turns["componenttext"].str.split().str.len().groupby(turns["transcriptid"]).sum()
    print(f"\nPilot: {len(pilot):,} calls from {pilot['gvkey'].nunique()} firms, "
          f"{pilot['call_date'].min():%Y-%m-%d} to {pilot['call_date'].max():%Y-%m-%d}")
    print("Calls per year:", pilot.groupby("call_year").size().to_dict())
    print(f"Words per call: median {words.median():,.0f}, total {words.sum():,.0f} "
          f"(roughly {words.sum() * 1.35 / 1e6:.1f}M tokens to send the whole pilot to an LLM once)")
    print(f"Labeling sheet: {len(sheet)} paragraphs -> {out / 'labeling_sheet.csv'}")
    log.info("Wrote %s", out)


if __name__ == "__main__":
    main()
