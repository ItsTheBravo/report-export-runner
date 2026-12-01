"""Rerun-safe exports with a run log.

Each export has a context key: a hash of everything that decides its content (the report's settings, the data, the
code). The first export of a key is rendered and kept in the cache folder; a rerun of the same key, after a crash, a
retry of the whole batch or a second click, returns that file byte for byte instead of rendering again. Files are
written under a temporary name and then renamed, so a failure never leaves half a file. Every export adds one line to
the run log (JSON lines): when, the format, the key's first 12 characters, whether it was rendered, reused or failed,
the seconds it took, its size and each failed attempt. The log holds no report content.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

SUFFIX = {"pdf": ".pdf", "pptx": ".pptx"}
KEEP_DAYS = 35


def write_atomically(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".part")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def append_log(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")


def prune(cache_dir: Path, keep_days: int = KEEP_DAYS, now: float | None = None) -> None:
    cutoff = (now or time.time()) - timedelta(days=keep_days).total_seconds()
    for old in cache_dir.glob("*-*.*"):
        if old.suffix in SUFFIX.values() and old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)


def export_once(kind: str, context_key: str, render: Callable[[Callable[[dict[str, Any]], None]], bytes], *,
                run_log: Path, cache_dir: Path, clock: Callable[[], float] = time.monotonic) -> tuple[bytes, bool]:
    """(the export, True when it was reused). render(note) makes the file; note(entry) records a failed attempt."""
    if kind not in SUFFIX:
        raise ValueError(f"unknown export kind {kind!r}")
    target = cache_dir / f"{kind}-{context_key}{SUFFIX[kind]}"
    entry: dict[str, Any] = {"at": datetime.now().isoformat(timespec="seconds"), "kind": kind,
                             "context": context_key[:12], "attempts": []}
    started = clock()
    if target.exists():
        data = target.read_bytes()
        append_log(run_log, {**entry, "outcome": "reused", "seconds": round(clock() - started, 2), "bytes": len(data)})
        return data, True
    try:
        data = render(entry["attempts"].append)
        if not data:
            raise RuntimeError("the export came back empty")
        write_atomically(target, data)
    except Exception as error:
        append_log(run_log, {**entry, "outcome": "failed", "seconds": round(clock() - started, 2),
                             "error": f"{type(error).__name__}: {str(error)[:300]}"})
        raise
    append_log(run_log, {**entry, "outcome": "rendered", "seconds": round(clock() - started, 2), "bytes": len(data)})
    prune(cache_dir)
    return data, False
