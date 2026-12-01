"""Render HTML report pages to one PDF in headless Chromium, with readiness waits and per-chunk retries.

A report is a list of pages; pages are printed in chunks (one browser page per chunk) so a long report never builds
one huge DOM. Before printing, the page must say it is ready: fonts loaded, images decoded, and every chart drawn
(the page's own script sets window.__reportReady, or window.__reportError if a chart failed). A chunk that times out,
reports an error or loses its browser is tried again after a short wait, in a fresh browser; chunks already printed
are kept. A chunk that prints the wrong number of pages is a fault in the report, not the browser, and stops at once.
"""
from __future__ import annotations

import time
from io import BytesIO
from typing import Any, Callable

READY_TIMEOUT_MS = 30_000
ATTEMPTS = 3
WAITS_S = (2.0, 5.0)
VIEWPORT = {"width": 1280, "height": 900}


class RenderNotReady(RuntimeError):
    """The page never said it was ready, or said a chart failed: worth another attempt in a fresh browser."""


def launch_browser(playwright: Any) -> Any:
    """Bundled Chromium, else the installed Edge or Chrome."""
    errors = []
    for channel in (None, "msedge", "chrome"):
        try:
            return playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        except Exception as error:  # noqa: BLE001
            errors.append(f"{channel or 'bundled'}: {error}")
    raise RuntimeError("no browser could be launched: " + " | ".join(errors))


class BrowserSession:
    """One browser and page, launched when first needed and thrown away after a failed attempt."""

    def __init__(self, playwright: Any, viewport: dict[str, int] = VIEWPORT) -> None:
        self._playwright, self._viewport, self._browser, self._page = playwright, viewport, None, None

    def page(self) -> Any:
        if self._page is None:
            self._browser = launch_browser(self._playwright)
            self._page = self._browser.new_page(viewport=self._viewport)
        return self._page

    def reset(self) -> None:
        browser, self._browser, self._page = self._browser, None, None
        if browser is not None:
            try:
                browser.close()
            except Exception:  # noqa: BLE001 - a crashed browser may not close cleanly
                pass


def wait_until_ready(page: Any, timeout_ms: int = READY_TIMEOUT_MS) -> None:
    """Fonts, images and the page's own charts; RenderNotReady if a chart failed or the page never got there."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.evaluate("() => Promise.all(Array.from(document.images).map(image => image.decode())).then(() => true)")
    try:
        page.wait_for_function("() => window.__reportReady === true || !!window.__reportError", timeout=timeout_ms)
    except PlaywrightTimeout as error:
        raise RenderNotReady(f"not ready after {timeout_ms} ms") from error
    failed = page.evaluate("() => window.__reportError || ''")
    if failed:
        raise RenderNotReady(f"a chart failed: {failed}")


def render_chunks_with_retries(chunks: list[Any], render_one: Callable[[Any, Any], Any], *, attempts: int = ATTEMPTS,
                               waits: tuple[float, ...] = WAITS_S, sleep: Callable[[float], None] = time.sleep,
                               log: Callable[[dict[str, Any]], None] | None = None,
                               session: Callable[[], Any] | None = None) -> list[Any]:
    """render_one(page, chunk) for each chunk in order. A Playwright error or RenderNotReady gets another attempt after
    a short wait in a fresh browser, up to `attempts`; finished chunks are kept. Any other error stops at once. `log`
    gets one entry per failed attempt; `session` replaces the real browser (tests)."""
    from playwright.sync_api import Error as PlaywrightError

    def run(browser: Any) -> list[Any]:
        results: list[Any] = []
        for number, chunk in enumerate(chunks, start=1):
            for attempt in range(1, attempts + 1):
                try:
                    results.append(render_one(browser.page(), chunk))
                    break
                except (PlaywrightError, RenderNotReady) as error:
                    browser.reset()
                    if log is not None:
                        log({"chunk": number, "of": len(chunks), "attempt": attempt, "error": str(error)[:300]})
                    if attempt == attempts:
                        raise RuntimeError(f"chunk {number} of {len(chunks)} failed {attempts} times; "
                                           f"last error: {error}") from error
                    sleep(waits[min(attempt - 1, len(waits) - 1)])
        return results

    if session is not None:
        browser = session()
        try:
            return run(browser)
        finally:
            browser.reset()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = BrowserSession(playwright)
        try:
            return run(browser)
        finally:
            browser.reset()


def render_pdf(chunks_html: list[tuple[str, int]], *, log: Callable[[dict[str, Any]], None] | None = None,
               session: Callable[[], Any] | None = None, sleep: Callable[[float], None] = time.sleep,
               fault: Callable[[str], None] | None = None) -> bytes:
    """chunks_html: (the chunk's HTML, how many pages it must print). One PDF of all the chunks, in order. `fault`
    is called with each chunk's HTML once the page is ready; the demo uses it to fail a first attempt on purpose."""
    from pypdf import PdfReader, PdfWriter

    def render_one(page: Any, chunk: tuple[str, int]) -> bytes:
        html, expected_pages = chunk
        page.set_content(html, wait_until="domcontentloaded")
        wait_until_ready(page)
        if fault is not None:
            fault(html)
        pdf = page.pdf(print_background=True, prefer_css_page_size=True)
        printed = len(PdfReader(BytesIO(pdf)).pages)
        if printed != expected_pages:
            raise RuntimeError(f"page-count mismatch: {expected_pages} report pages printed as {printed}")
        return pdf

    parts = render_chunks_with_retries(chunks_html, render_one, log=log, session=session, sleep=sleep)
    writer = PdfWriter()
    for part in parts:
        for page in PdfReader(BytesIO(part)).pages:
            writer.add_page(page)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
