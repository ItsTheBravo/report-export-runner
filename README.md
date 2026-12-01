# report-export-runner

Export a batch of report decks to PDF in headless Chromium, so a weekly reporting run finishes even when the browser
misbehaves, can be rerun safely after a failure, and leaves a log of what happened.

## Problem

A weekly scorecard is exported from a Streamlit report app to PDF and PowerPoint: Playwright loads each page's HTML,
waits for the charts the browser draws, and prints it. Before this work, the export was tried at most twice, each time
from the first page, and only for browser errors. A chart that hadn't finished drawing failed the export outright.
Nothing recorded which exports ran, how long they took or why one failed, and exporting the same report twice rendered
it twice.

## Approach

- **Wait for the page, then check what printed.** Fonts loaded, images decoded and every chart drawn (the page sets
  `window.__reportReady`, or `window.__reportError` if a chart failed) before printing; afterwards the printed page count
  must match the report's ([export_runner/render.py](export_runner/render.py)).
- **Retry the chunk, not the run.** Pages print in chunks of four. A chunk that times out, isn't ready or loses its
  browser is tried again after 2 s, then 5 s, in a fresh browser, up to three times; chunks already printed are kept. A
  fault in the report itself (the wrong page count) stops at once instead of being retried.
- **Rerun-safe output.** Each deck is keyed by a hash of its settings, the data file and the code. The first export of
  a key is kept; a rerun returns that file byte for byte, so rerunning a half-finished batch only renders what is
  missing. Files are written under a temporary name and renamed, so a failure never leaves half a file
  ([export_runner/runlog.py](export_runner/runlog.py)).
- **A run log.** One JSON line per export: when, the format, the key's first 12 characters, rendered, reused or failed,
  the seconds, the size and each failed attempt. It holds no report content.
- **Any browser.** Bundled Chromium, else the installed Edge or Chrome.

## Result

- The same design is now in the weekly scorecard app's PDF and PowerPoint exports (1 Dec 2026). That app's 481
  tests pass, among them its real Playwright renders, plus 4 new tests for the retries and the run log.
- On the synthetic batch here (three 10-page decks, on a laptop): a clean run takes about 6 to 7 seconds a deck. With
  every chunk's first attempt failed on purpose (`--simulate-flaky`), all three decks still complete: 9 failed
  attempts, each retried, at about 25 to 32 seconds a deck, mostly the waits and fresh browsers. A rerun reuses all
  three decks in about 0.01 seconds each, byte for byte.

## Guardrails

- Synthetic data only ([export_runner/synthetic.py](export_runner/synthetic.py)): made-up regions, products and weeks.
  Pages are loaded with `set_content`, so nothing is fetched from the network.
- Retries are bounded (three a chunk) and only for browser and readiness faults; content faults fail fast.
- Atomic writes; cached files older than 35 days are deleted on the next export.
- The run log holds hashes and counts, never report content.
- Headless and non-interactive: nothing waits for a person, and a failed batch exits with code 1.

## Run it on the synthetic input

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m export_runner examples/decks.json --out out                       # renders three decks; out/export_runs.jsonl
python -m export_runner examples/decks.json --out out                       # again: every deck reused
python -m export_runner examples/decks.json --out out-flaky --simulate-flaky # first attempts fail on purpose; retried
python -m pytest -q
```

The synthetic data file is generated on the first run (seeded, so it is the same every time).

## Files

| File | What it does |
|---|---|
| `export_runner/render.py` | Browser launch with fallback, readiness waits, per-chunk retries, PDF printing and merging |
| `export_runner/runlog.py` | Rerun-safe exports keyed by context, atomic writes, the run log, cache pruning |
| `export_runner/synthetic.py` | The synthetic data and report pages, with charts drawn after the page loads |
| `export_runner/cli.py` | The batch: one PDF per deck, a summary line per deck |
| `tests/test_export_runner.py` | Reruns, failure logging, retries through a fake browser, and the routine end to end in a real one |
