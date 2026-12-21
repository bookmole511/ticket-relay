"""Tests for ticket file stability and glob filtering."""

from __future__ import annotations

import json
from pathlib import Path

from ticket_watcher import TicketWatcher


def _write(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def test_empty_file_is_not_stable(tmp_path: Path) -> None:
    """A zero-byte file is never returned as a candidate."""

    watcher = TicketWatcher(tmp_path, min_stable_seconds=0)
    empty = tmp_path / "empty.json"
    empty.touch()
    assert watcher.poll(now=0) == []
    assert watcher.poll(now=1) == []


def test_stable_json_is_returned_after_second_poll(tmp_path: Path) -> None:
    """An unchanged non-empty JSON file is returned after a later poll."""

    watcher = TicketWatcher(tmp_path, min_stable_seconds=0.5)
    ticket = tmp_path / "ticket.json"
    _write(ticket, json.dumps({"type": 1}))
    assert watcher.poll(now=0) == []
    assert watcher.poll(now=0.4) == []
    discovered = watcher.poll(now=0.5)
    assert discovered == [ticket.resolve()]


def test_non_json_files_are_ignored(tmp_path: Path) -> None:
    """The default glob ignores files that are not JSON."""

    watcher = TicketWatcher(tmp_path, min_stable_seconds=0)
    _write(tmp_path / "notes.txt", "hello")
    ticket = tmp_path / "ticket.json"
    _write(ticket, json.dumps({"type": 2}))
    watcher.poll(now=0)
    discovered = watcher.poll(now=1)
    assert discovered == [ticket.resolve()]


def test_growing_file_resets_stability(tmp_path: Path) -> None:
    """A file whose size changes must be observed again before it is stable."""

    watcher = TicketWatcher(tmp_path, min_stable_seconds=0.5)
    ticket = tmp_path / "ticket.json"
    _write(ticket, "{")
    watcher.poll(now=0)
    _write(ticket, json.dumps({"type": 1}))
    assert watcher.poll(now=1) == []
    discovered = watcher.poll(now=1.5)
    assert discovered == [ticket.resolve()]
