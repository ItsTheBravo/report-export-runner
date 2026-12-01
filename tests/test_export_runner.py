"""Rerun-safe exports with a run log, per-chunk retries, and the whole routine end to end on synthetic decks."""
import json

import pytest

from export_runner import cli
from export_runner.render import RenderNotReady, render_chunks_with_retries
from export_runner.runlog import export_once


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_rerun_of_the_same_context_returns_the_same_file_without_rendering(tmp_path):
    calls = []

    def render(note):
        calls.append(1)
        return b"%PDF-first"

    first = export_once("pdf", "abc123def456789", render, run_log=tmp_path / "runs.jsonl", cache_dir=tmp_path / "c")
    again = export_once("pdf", "abc123def456789", render, run_log=tmp_path / "runs.jsonl", cache_dir=tmp_path / "c")
    assert first == (b"%PDF-first", False) and again == (b"%PDF-first", True) and len(calls) == 1
    assert [line["outcome"] for line in lines(tmp_path / "runs.jsonl")] == ["rendered", "reused"]


def test_a_failed_export_is_logged_leaves_no_file_and_renders_again_next_time(tmp_path):
    def broken(note):
        note({"chunk": 1, "of": 1, "attempt": 1, "error": "timeout"})
        raise RuntimeError("chunk 1 of 1 failed 3 times")

    with pytest.raises(RuntimeError):
        export_once("pdf", "k1", broken, run_log=tmp_path / "runs.jsonl", cache_dir=tmp_path / "c")
    assert not (tmp_path / "c").exists() or not list((tmp_path / "c").iterdir())
    assert export_once("pdf", "k1", lambda note: b"%PDF-ok", run_log=tmp_path / "runs.jsonl",
                       cache_dir=tmp_path / "c") == (b"%PDF-ok", False)
    failed, rendered = lines(tmp_path / "runs.jsonl")
    assert failed["outcome"] == "failed" and len(failed["attempts"]) == 1 and rendered["outcome"] == "rendered"


class FakeBrowser:
    def __init__(self):
        self.resets = 0

    def page(self):
        return "page"

    def reset(self):
        self.resets += 1


def test_a_chunk_that_is_not_ready_is_retried_in_a_fresh_browser_and_finished_chunks_are_kept():
    rendered, waits, notes, browser = [], [], [], FakeBrowser()
    failures = {"b": 2}

    def render_one(page, chunk):
        rendered.append(chunk)
        if failures.get(chunk, 0):
            failures[chunk] -= 1
            raise RenderNotReady("chart not drawn")
        return chunk.upper()

    out = render_chunks_with_retries(["a", "b", "c"], render_one, sleep=waits.append, log=notes.append,
                                     session=lambda: browser)
    assert out == ["A", "B", "C"] and rendered == ["a", "b", "b", "b", "c"]
    assert waits == [2.0, 5.0] and [note["attempt"] for note in notes] == [1, 2] and browser.resets == 3


def test_a_fault_in_the_report_is_not_retried_and_a_chunk_gives_up_after_three_attempts():
    calls = []

    def mismatch(page, chunk):
        calls.append(chunk)
        raise RuntimeError("page-count mismatch")

    with pytest.raises(RuntimeError, match="page-count mismatch"):
        render_chunks_with_retries(["a"], mismatch, sleep=lambda s: None, session=FakeBrowser)
    assert calls == ["a"]

    def never_ready(page, chunk):
        raise RenderNotReady("chart not drawn")

    with pytest.raises(RuntimeError, match="chunk 1 of 1 failed 3 times"):
        render_chunks_with_retries(["a"], never_ready, sleep=lambda s: None, session=FakeBrowser)


def browser_available():
    try:
        from playwright.sync_api import sync_playwright

        from export_runner.render import launch_browser
        with sync_playwright() as playwright:
            launch_browser(playwright).close()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not browser_available(), reason="needs Playwright and a browser (python -m playwright install chromium)")
def test_the_routine_renders_every_page_and_a_rerun_reuses_every_deck_byte_for_byte(tmp_path):
    batch = tmp_path / "decks.json"
    batch.write_text(json.dumps({"data": "sales.csv", "decks": [
        {"name": "north", "region": "North", "weeks": ["W1", "W2"]}]}), encoding="utf-8")
    first = cli.run(batch, tmp_path / "out")
    pdf = (tmp_path / "out" / "north.pdf").read_bytes()
    from io import BytesIO

    from pypdf import PdfReader
    assert first[0]["outcome"] == "rendered" and len(PdfReader(BytesIO(pdf)).pages) == 10
    second = cli.run(batch, tmp_path / "out")
    assert second[0]["outcome"] == "reused" and (tmp_path / "out" / "north.pdf").read_bytes() == pdf
