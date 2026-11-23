# In the CEO's Mind

> 🚧 **Work in progress.** The project started in November 2026. This README will grow as the work does.

**Applied Finance Project (AFP)** · Master of Financial Engineering (MFE) · UC Berkeley, Haas School of Business

**Team:** Reza Zamani ([@rezazamani2329](https://github.com/rezazamani2329)), [teammate name], [teammate name]

**Supervisors:** Prof. Ali Kakhbod, Prof. Amir Kermani, Bernardo Maciel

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

WRDS data is licensed and is **never committed** to this repo. `data/` is git-ignored.

## Readings
- [Research Design Map](readings/In_the_CEOs_Mind_Research_Design_Map.pdf): the anchor paper, theories, measurement, data and a menu of designs
- [Theories and How We Test Them](readings/In_the_CEOs_Mind_Theories_and_Tests.pdf): 15 theories, each with a hypothesis, LLM variable and test specification

## Repository layout
```
data/raw/        raw data pulls (git-ignored)
data/processed/  cleaned panels (git-ignored)
src/             pipeline code
notebooks/       exploration
paper/           drafts and figures
readings/        design notes and references
```

## Progress log
- **2026-11-23:** Chose the topic. Drafted the research design map and the theories-and-tests guide. Set out the data plan. Set up this repo.

## Next steps
- [ ] Confirm that Berkeley's WRDS subscription includes Capital IQ Transcripts
- [ ] Discuss the design menu with the supervisors
- [ ] Pull a pilot sample of transcripts and hand-label it
