# In the CEO's Mind

> 🚧 **Work in progress.** The project started in November 2026. This README will grow as the work does.

**Applied Finance Project (AFP)** · Master of Financial Engineering (MFE) · UC Berkeley, Haas School of Business

**Team:** Reza Zamani, Rasoul, Smarajit and Paraj

**Supervisors:** Prof. Ali Kakhbod, Prof. Amir Kermani

---

## Motivation
In *In the Fed's Mind* (Kakhbod, Kermani and Maciel, [NBER Working Paper 35016](https://www.nber.org/papers/w35016), March 2026), an LLM reads FOMC records from 1937 to 2025 and measures whether the Fed attributes inflation to **demand** or **supply**. The Fed responds strongly to demand-driven inflation and barely to supply-driven inflation, and the two kinds of narrative move asset prices differently.

This project asks the same question about **CEOs**. Earnings call transcripts act as the CEO's "FOMC minutes": each quarter, management explains what drove revenue, margins and earnings.

## Research questions
1. **Measurement:** when CEOs explain results, how much do they attribute them to demand or supply, to temporary or persistent shocks, and to the firm or to the macro economy?
2. **Real decisions:** do these attributions predict capex, hiring, inventories, leverage, payouts and guidance? This is the corporate version of the Fed's Taylor-rule response.
3. **Self-serving attribution:** do CEOs credit themselves for good quarters and blame outside forces for bad ones?
4. **Asset pricing:** do the narratives predict stock returns, earnings surprises and volatility?
5. **Stretch goals:** the intraday price reaction during the call, and strategic framing tested with natural experiments.

## Approach
1. **Build the attribution index.** An LLM pipeline in two stages, following the anchor paper: (i) extract every cause management cites, with a quote, direction and importance; (ii) classify each reason by source (demand or supply), persistence, locus (firm, industry or macro) and controllability. Then aggregate to net shares per firm-quarter.
2. **Validate it.** Compare with a hand-labeled sample, check the scores against realized fundamentals, and test for look-ahead bias by masking dates and entities.
3. **Panel regressions.** Regress firm outcomes on the scores with firm and time fixed effects, controlling for tone, size, q, cash flow and earnings surprise.
4. **Asset pricing tests.** Portfolio sorts and return regressions, plus earnings-surprise and event-study tests.
5. **Theory horse race.** Rational inference, q-theory, extrapolation, self-serving bias, overconfidence and others predict different signs for the same coefficients, so the tests can tell them apart.

## Data
- **WRDS:** Capital IQ Transcripts, Compustat (quarterly and annual), CRSP, I/B/E/S (incl. guidance), CCM / IBES / CIQ link tables; optionally SDC Platinum and ExecuComp
- **Databento:** intraday prices around calls
- **SEC EDGAR:** 10-Q MD&A text
- **FRED / NY Fed:** macro series (GDP, ISM, PPI, GSCPI)


## Getting the data

The pulls live in `src/data/`. Each script takes `--start` and `--end`, and defaults to a small sample (calendar 2020) so the first runs are quick. Output goes to `data/raw/` as parquet, which git ignores because WRDS data is licensed.

### Setup (once)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -c "import wrds; db = wrds.Connection(); db.create_pgpass_file(); db.close()"
```
The last line asks for your WRDS username and password (and Duo) once and saves them to `~/.pgpass`, outside the repo. Set `WRDS_USERNAME` or pass `--wrds-user` if your local user name differs. For Databento, `export DATABENTO_API_KEY=...` in your shell. Never put either in the repo.

### Run order
Run the commands from the repo root.

| Step | Command | What it does |
|---|---|---|
| 1 | `python -m src.data.wrds_check_and_transcripts --check-only` | Prints what our WRDS account can read, starting with Capital IQ Transcripts (the gating item), and ends with a verdict |
| 2 | `python -m src.data.wrds_check_and_transcripts --start 2020-01-01 --end 2020-03-31 --with-text` | Earnings call transcripts: one row per call, speakers with speaker type, component text, and the CIQ to gvkey link |
| 3 | `python -m src.data.wrds_links` | CCM (gvkey to permno) and I/B/E/S to CRSP links |
| 4 | `python -m src.data.wrds_compustat` | `comp.fundq` plus annual items from `comp.funda` (employees, capex, R&D, payouts) |
| 5 | `python -m src.data.wrds_crsp --freq monthly` | CRSP monthly (add `--freq daily` for daily; see the note on formats) |
| 6 | `python -m src.data.wrds_ibes` | EPS consensus, actuals, surprises and company guidance |
| 7 | `python -m src.data.databento_intraday --calls calls.csv` | Prices minute bars around each call; add `--download --max-cost 5` to fetch them |

Add `-v` to any command for debug output. Text is large (roughly 50 to 100 KB per call), so try a quarter before a year.

### Full pull (all years)
`python -m src.data.pull_all` runs steps 3 to 6 and then the transcripts for every year from 2004 to today. Fundamentals and returns start two years earlier so lagged variables exist. Add `--dry-run` to see the steps first, or `--only transcripts --first-year 2020 --last-year 2020` to pull one piece.

- **Time:** 0.9 hours on the team's Windows server (2026-12-06), almost all of it transcript text. Over a slower connection it can take much longer: from a laptop the text came in at 0.11 to 0.15 s per call, which would be 15 to 20 hours. WRDS has 418k earnings calls in all.
- **Size:** about 20 GB of raw text, smaller as parquet. Leave 50 GB free.
- **Memory:** transcript text and CRSP daily are pulled one year at a time, each step in its own process, so 16 GB of RAM is enough.
- **Restarts:** a step whose file is already in `data/raw/` is skipped, so if the run stops, run the same command again. Failed steps are listed at the end, and rerunning retries just those.
- **Username:** set `WRDS_USERNAME` first. Without it the pulls wait at a hidden password prompt and look frozen.

### Running the full pull on a Windows server
In PowerShell, from the folder you want the repo in:
```powershell
git clone https://github.com/rezazamani2329/In-the-CEO-s-Mind.git
cd In-the-CEO-s-Mind
py -m venv .venv
.venv\Scripts\Activate.ps1      # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
python -c "import wrds; db = wrds.Connection(); db.create_pgpass_file(); db.close()"
$env:WRDS_USERNAME = "your_wrds_username"
python -m src.data.pull_all --only transcripts --first-year 2020 --last-year 2020   # test one year first
python -m src.data.pull_all *>&1 | Tee-Object -FilePath pull_all.log
```
- **On an existing Python 3.7 environment** (for example a shared conda env you can't replace), skip `requirements.txt`: it asks for pandas 2, which would try to upgrade the shared env. Install instead `pip install "wrds==3.1.5" "pyarrow<13"`. `wrds` 3.1.6 fails on 3.7 with `SyntaxError: (err=)`; 3.1.5 is the last version that runs on 3.7, and pyarrow 12 is the last that supports 3.7. The code itself runs on 3.7 with pandas 1.3.
- The `create_pgpass_file` line asks for your WRDS password and a Duo approval once, and saves the password to `%APPDATA%\postgresql\pgpass.conf`.
- `$env:WRDS_USERNAME` lasts only for that PowerShell window. To keep it, run `setx WRDS_USERNAME your_wrds_username` once and open a new window.
- Each step opens a new WRDS connection. Watch the test year: if Duo asks for approval on every connection, the full run will stall overnight waiting for one.
- Run it in a session that stays open after you disconnect (for example, disconnect from Remote Desktop rather than signing out) and make sure the server doesn't sleep. If it stops anyway, rerun the same command and it picks up where it left off.
- The data stays in `data\raw\` on the server. It is licensed WRDS data: git ignores it, so don't copy it anywhere public.

### Building the call table
After the pull, `python -m src.data.build_calls` writes `data/processed/calls.parquet`: one row per earnings call (418,178 calls) with its gvkey, permno, Compustat fiscal quarter, I/B/E/S ticker, EPS actual, consensus and surprise, and the stock's abnormal return around the call. Every later step joins to it. It reads only `data/raw/`, takes about 30 seconds and about 3 GB of memory, and doesn't need the transcript text. `--years 2020` builds one year.

The script's docstring explains how each link is made. Three things to know before using it:
- **Not every call has a return.** CRSP covers US-listed stocks only, and the CRSP pull keeps ordinary common shares of US-incorporated firms, so foreign firms, ADRs, REITs and funds have no return. About 46% of all calls have CAR[-1,+1].
- **Two kinds of duplicate calls are flagged, not dropped:** `prerecorded` (CIQ lists some calls twice, live and pre-recorded) and `n_calls_same_quarter` (more than one call matched to a firm-quarter). Drop them in the analysis.
- **Don't compare `eps_surprise` across firms.** I/B/E/S restates past EPS for later splits, so the raw numbers can be in the millions after big reverse splits. Use `suescore` across firms.

### Building the LLM pilot sample
`python -m src.data.build_pilot` draws the pilot the design map calls for: one industry (manufacturing, SIC 2000-3999), 2019 to 2023, about 2,000 calls. It takes 100 random US manufacturing firms with calls in at least 18 of the 20 quarters and keeps all their calls, so the pilot is a panel (1,974 calls). It writes to `data/processed/pilot/`:
- `pilot_turns.parquet`: every speaker turn with its text, the input for the LLM's Stage 1;
- `transcripts/`: one readable .txt per call;
- `labeling_sheet.csv` with `labeling_guide.md`: 300 executive paragraphs to hand-label on the four axes (source, persistence, locus, controllability), with the firm and date hidden; `labeling_key.csv` maps them back to calls.

It needs `calls.parquet` and the 2019-2023 transcript text in `data/raw/`. `--firms`, `--label-items` and `--seed` change the sample.

### Notes and things to check on the first run
- **Column guard.** Every query first checks which columns exist and skips (with a warning) any that do not, so a renamed column gives a warning, not a crash. Read the warnings on the first run.
- **Transcript tables.** The scripts look for `wrds_transcript_detail`, `wrds_transcript_person` and `ciqtranscriptcomponent` in `ciq_transcripts`, then `ciq`, and for the gvkey link `wrds_gvkey` in `ciq`, then `ciq_common`. Earnings calls are key development event type 48.
- **One version per call.** CIQ keeps several versions of a transcript. We keep one per `keydevid`, preferring edited and proofed copies. The collection type names are a best guess; the script prints the real ones, so check them.
- **CRSP formats.** The default is CRSP's current CIZ format (`msf_v2`, `dsf_v2`), where delisting returns are already in the return. The legacy files (`--format siz`) stopped updating at the end of 2024; there the script merges `msedelist`/`dsedelist` and fills missing performance delisting returns with -30%.
- **I/B/E/S guidance.** `ibes.det_guidance` column names are the least certain of all the tables; check the warnings.
- **Databento costs money.** The script always prices the request first and downloads only below `--max-cost`. `calls.csv` needs `ticker` and `call_start` (UTC).

## Readings
- [Research Design Map](readings/In_the_CEOs_Mind_Research_Design_Map.pdf): the anchor paper, theories, measurement, data and a menu of designs
- [Theories and How We Test Them](readings/In_the_CEOs_Mind_Theories_and_Tests.pdf): 15 theories, each with a hypothesis, LLM variable and test specification

## Repository layout
```
data/raw/        raw data pulls (git-ignored)
data/processed/  cleaned panels (git-ignored)
src/data/        WRDS and Databento pulls
src/             pipeline code
notebooks/       exploration
paper/           drafts and figures
readings/        design notes and references
```

## Progress log
- **2026-12-08:** Built the call-level table (`build_calls`): 418,178 calls, each linked to gvkey, permno, the Compustat quarter, I/B/E/S earnings and the return around the call. Same result on the Mac and the server. Added the LLM pilot sample (`build_pilot`): 100 US manufacturing firms, 2019-2023, 1,974 calls, and a 300-paragraph labeling sheet.
- **2026-12-06:** Pulled the full sample on the team's Windows server in 0.9 hours with `python -m src.data.pull_all`: transcripts (call list, speakers, full text) for every year from Sep 2004 to Nov 2026, about 418k calls (count from WRDS); CRSP daily and monthly, Compustat quarterly and annual, and I/B/E/S from 2002; and the CCM, I/B/E/S-CRSP and CIQ-gvkey links. Transcript text is 0.4 to 0.6 GB of parquet per recent year. CRSP ends on 2025-12-31 (its annual update), so the 2026 calls have no CRSP returns yet; the 2026 CRSP daily file is empty and must be deleted and pulled again once CRSP adds 2026. The server's shared `g25` env runs Python 3.7, which needs `wrds` 3.1.5 (see the Windows notes above).
- **2026-11-23:** Pulled the 2020 pilot sample: 26,713 earnings call transcripts with full text from 7,965 firms, of which 7,945 firms (26,667 calls) match a Compustat gvkey.
- **2026-11-23:** WRDS access check passed: Capital IQ Transcripts available (1.32M earnings call transcripts, 16,713 firms, Sep 2004 to Nov 2026), along with Compustat, CRSP, I/B/E/S, the link tables and ExecuComp. I/B/E/S guidance (`ibes.det_guidance`) is not readable yet.
- **2026-11-23:** WRDS access through Berkeley confirmed working.
- **2026-11-23:** Added the first data pulls (WRDS access check and transcripts, Compustat, CRSP, I/B/E/S, links, Databento).
- **2026-11-23:** Chose the topic. Drafted the research design map and the theories-and-tests guide. Set out the data plan. Set up this repo.

## Next steps
- [x] Confirm that Berkeley's WRDS subscription includes Capital IQ Transcripts
- [ ] Discuss the design menu with the supervisors
- [x] Pull a pilot sample of transcripts (2020)
- [x] Pull the full sample: transcripts 2004-2026, Compustat, CRSP, I/B/E/S and the link tables
- [ ] Pull 2026 CRSP once the annual update adds it
- [ ] Build the pilot on the server and hand-label the 300-paragraph sheet (two coders)
- [ ] Write the Stage 1 and Stage 2 prompts and run them on the pilot
