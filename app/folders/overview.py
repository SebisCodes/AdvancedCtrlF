"""State of all folder indexes."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from . import indexer, storage


def get_state(con: sqlite3.Connection, root: Path, signature: str) -> tuple[str, indexer.Changes]:
    """Compare an index with its folder.

    Args:
        con (sqlite3.Connection): the index.
        root (Path): real path of the folder.
        signature (str): see storage.get_signature.
    Returns:
        tuple[str, indexer.Changes]: "current", "changed", "missing" (the folder is gone),
            "incomplete" (an update is running or was interrupted) or "outdated" (the next update
            builds the index anew), and the differences.
    """
    if not root.is_dir():
        return "missing", indexer.Changes()
    changes = indexer.find_changes(con, *indexer.collect_files(root))
    if storage.get_meta(con, "complete") != "1":
        return "incomplete", changes
    if storage.get_meta(con, "signature") != signature:
        return "outdated", changes
    return ("changed" if changes.has_changes else "current"), changes


def collect_folders(config: dict) -> list[dict]:
    """Describe every indexed folder.

    Args:
        config (dict): settings of the program.
    Returns:
        list[dict]: "folder", "state", "documents", "passages", "added", "changed", "removed",
            "updated" (ISO 8601) and "index_bytes" per folder.
    """
    out = []
    for root in storage.find_roots():
        entry = {"folder": str(root), "state": "damaged", "documents": 0, "passages": 0, "added": 0, "changed": 0,
                 "removed": 0, "updated": "", "index_bytes": storage.get_database_path(root).stat().st_size}
        try:
            with closing(storage.open_snapshot(root)) as con:
                entry["state"], changes = get_state(con, root, storage.get_signature(config))
                entry.update(added=len(changes.added), changed=len(changes.changed), removed=len(changes.removed),
                             documents=con.execute("SELECT count(*) FROM files").fetchone()[0],
                             passages=con.execute("SELECT count(*) FROM passages").fetchone()[0],
                             updated=storage.get_meta(con, "updated"))
        except (storage.IndexUnusable, sqlite3.DatabaseError):
            pass
        out.append(entry)
    return out
