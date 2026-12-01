"""Export a batch of report decks to PDF: rerun-safe, with retries and a run log.

    python -m export_runner examples/decks.json --out out
    python -m export_runner examples/decks.json --out out --simulate-flaky   # fail each chunk's first attempt on purpose

Each deck in the batch file names a region and its weeks. A deck whose context (its settings, the data file and this
code) was exported before is reused, not rendered again, so rerunning a half-finished batch only renders what is
missing. Output: out/<deck>.pdf, out/cache/ and out/export_runs.jsonl (the run log).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from . import render, synthetic
from .runlog import export_once, write_atomically

CHUNK_PAGES = 4
CODE = [Path(render.__file__), Path(synthetic.__file__), Path(__file__)]


def context_key(deck: dict, data_file: Path) -> str:
    digest = hashlib.sha256(json.dumps(deck, sort_keys=True).encode("utf-8"))
    for path in [data_file, *CODE]:
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def chunks_for(pages: list[dict]) -> list[tuple[str, int]]:
    groups = [pages[start:start + CHUNK_PAGES] for start in range(0, len(pages), CHUNK_PAGES)]
    return [(synthetic.chunk_html(group), len(group)) for group in groups]


def flaky_once():
    failed: set[str] = set()

    def fault(html: str) -> None:
        if html not in failed:
            failed.add(html)
            raise render.RenderNotReady("simulated: a chart wasn't drawn on the first attempt")
    return fault


def run(batch: Path, out: Path, simulate_flaky: bool = False) -> list[dict]:
    decks = json.loads(batch.read_text(encoding="utf-8"))
    data_file = batch.parent / decks["data"]
    if not data_file.exists():
        synthetic.make_data(data_file)
    rows = synthetic.load(data_file)
    summary = []
    for deck in decks["decks"]:
        started = time.monotonic()
        pages = synthetic.pages_for(rows, deck["region"], deck["weeks"])
        notes: list[dict] = []

        def make(note, pages=pages):
            def both(entry):
                notes.append(entry)
                note(entry)
            return render.render_pdf(chunks_for(pages), log=both, fault=flaky_once() if simulate_flaky else None)

        data, reused = export_once("pdf", context_key(deck, data_file), make, run_log=out / "export_runs.jsonl",
                                   cache_dir=out / "cache")
        write_atomically(out / f"{deck['name']}.pdf", data)
        summary.append({"deck": deck["name"], "outcome": "reused" if reused else "rendered", "pages": len(pages),
                        "failed_attempts": len(notes), "seconds": round(time.monotonic() - started, 2)})
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a batch of report decks to PDF.")
    parser.add_argument("batch", type=Path)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--simulate-flaky", action="store_true")
    args = parser.parse_args(argv)
    try:
        for line in run(args.batch, args.out, args.simulate_flaky):
            print(json.dumps(line))
    except RuntimeError as error:
        print(f"export failed: {error}", file=sys.stderr)
        return 1
    return 0
