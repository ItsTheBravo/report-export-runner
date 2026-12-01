"""A synthetic weekly report, so the routine can run anywhere: made-up sales by region, product and week.

Each report page has a heading, a small table and a bar chart that the page draws after it loads, the way real report
charts do; the page sets window.__reportReady once every chart is drawn. Nothing here comes from a real business.
"""
from __future__ import annotations

import csv
import html
import json
import random
from pathlib import Path

REGIONS = ("North", "South", "East", "West")
PRODUCTS = tuple(f"Product {letter}" for letter in "ABCDEFGHIJ")
WEEKS = tuple(f"W{number}" for number in range(1, 9))
PAGE_CSS = """
@page { size: 297mm 210mm; margin: 0; }
body { margin: 0; font-family: Arial, sans-serif; color: #222; }
.page { width: 297mm; height: 210mm; padding: 14mm; box-sizing: border-box; page-break-after: always; }
.page:last-child { page-break-after: auto; }
h1 { font-size: 20pt; margin: 0 0 6mm; } table { border-collapse: collapse; font-size: 10pt; margin-bottom: 6mm; }
td, th { border-bottom: 1px solid #ccc; padding: 2mm 4mm; text-align: right; } th:first-child, td:first-child { text-align: left; }
"""
CHART_SCRIPT = """
window.__reportReady = false;
setTimeout(() => {
  try {
    for (const box of document.querySelectorAll('.chart')) {
      const values = JSON.parse(box.dataset.values), top = Math.max(...values, 1);
      const bars = values.map((v, i) => `<rect x="${i * 60 + 10}" y="${200 - 180 * v / top}" width="40" height="${180 * v / top}" fill="#4a6fa5"/>`);
      box.innerHTML = `<svg width="${values.length * 60 + 20}" height="210">${bars.join('')}</svg>`;
    }
    window.__reportReady = true;
  } catch (error) { window.__reportError = String(error); }
}, 50);
"""


def make_data(path: Path, seed: int = 7) -> Path:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["region", "product", "week", "units"])
        for region in REGIONS:
            for product in PRODUCTS:
                for week in WEEKS:
                    writer.writerow([region, product, week, rng.randint(40, 400)])
    return path


def load(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [{**row, "units": int(row["units"])} for row in csv.DictReader(handle)]


def pages_for(rows: list[dict], region: str, weeks: list[str]) -> list[dict]:
    """One page per product: its units in each week for the region."""
    pages = []
    for product in PRODUCTS:
        units = {row["week"]: row["units"] for row in rows if row["region"] == region and row["product"] == product}
        pages.append({"title": f"{region}: {product}", "weeks": weeks, "units": [units.get(week, 0) for week in weeks]})
    return pages


def chunk_html(pages: list[dict]) -> str:
    body = []
    for page in pages:
        header = "".join(f"<th>{html.escape(week)}</th>" for week in page["weeks"])
        cells = "".join(f"<td>{value:,}</td>" for value in page["units"])
        body.append(f'<section class="page"><h1>{html.escape(page["title"])}</h1>'
                    f"<table><tr><th>Units</th>{header}</tr><tr><td>Week</td>{cells}</tr></table>"
                    f"<div class=\"chart\" data-values='{json.dumps(page['units'])}'></div></section>")
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{PAGE_CSS}</style></head>"
            f"<body>{''.join(body)}<script>{CHART_SCRIPT}</script></body></html>")
