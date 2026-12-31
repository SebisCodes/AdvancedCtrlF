"""Brings the index of a folder up to date: added and changed files are read, removed ones dropped."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..extractors import Context, is_archive
from ..search import SearchIndex, set_stemming_off, tokenize
from ..store import list_folder, read_document
from . import storage

COMMIT_SECONDS = 10       # work kept when an update is interrupted: everything up to the last commit
MAX_NAME_WORDS = 60       # words of path and outer headings kept with every passage


@dataclass
class FileState:
    """Size and time of a file on disk."""
    path: Path
    size: int
    mtime: int


@dataclass
class Changes:
    """Difference between a folder and its index, as paths inside the folder."""
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unnamed: int = 0      # files whose names are not valid Unicode

    @property
    def has_changes(self) -> bool:
        """bool: True when the index differs from the folder."""
        return bool(self.added or self.changed or self.removed)


@dataclass
class Summary:
    """Result of an update."""
    added: int = 0
    changed: int = 0
    removed: int = 0
    unchanged: int = 0
    documents: int = 0
    passages: int = 0
    unnamed: int = 0
    rebuilt: bool = False
    problems: list[tuple[str, str]] = field(default_factory=list)


def collect_files(root: Path) -> tuple[dict[str, FileState], int]:
    """List the documents that really lie inside a folder.

    Links are left out, and every directory is resolved once, so that a junction or a mounted
    link that leads outside contributes no file.

    Args:
        root (Path): real path of the folder.
    Returns:
        tuple[dict[str, FileState], int]: path inside the folder (with "/") -> state, and the
            number of files whose names are not valid Unicode.
    """
    files: dict[str, FileState] = {}
    inside: dict[Path, bool] = {}
    unnamed = 0
    for path in list_folder(root):
        parent = path.parent
        if parent not in inside:
            real = parent.resolve()
            inside[parent] = real == root or root in real.parents
        if not inside[parent]:
            continue
        name = path.relative_to(root).as_posix()
        try:
            name.encode("utf-8")
            stat = path.stat(follow_symlinks=False)
        except UnicodeEncodeError:
            unnamed += 1
            continue
        except OSError:                       # the file is gone
            continue
        files[name] = FileState(path, stat.st_size, stat.st_mtime_ns)
    return files, unnamed


def find_changes(con: sqlite3.Connection, files: dict[str, FileState], unnamed: int = 0) -> Changes:
    """Compare a folder with its index by path, size and time.

    Args:
        con (sqlite3.Connection): the index.
        files (dict[str, FileState]): see collect_files.
        unnamed (int): see collect_files.
    Returns:
        Changes: the differences.
    """
    known = {path: (size, mtime) for path, size, mtime in con.execute("SELECT path, size, mtime FROM files")}
    return Changes(added=[p for p in files if p not in known],
                   changed=[p for p, f in files.items() if p in known and known[p] != (f.size, f.mtime)],
                   removed=[p for p in known if p not in files], unnamed=unnamed)


def get_sha256(path: Path) -> str:
    """Checksum of a file.

    Args:
        path (Path): the file.
    Returns:
        str: SHA-256 as hex digits.
    """
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") \
            else hashlib.sha256(f.read()).hexdigest()


def read_file(name: str, state: FileState, ctx: Context) -> dict:
    """Read one file into a document record with its passages.

    Args:
        name (str): path inside the folder.
        state (FileState): the file.
        ctx (Context): settings and OCR engine.
    Returns:
        dict: "kind", "status", "message", "lang" and "chunks", see store.read_document.
    """
    doc = {"name": state.path.name, "display_name": name}
    limit = ctx.config.get("max_file_mb", 500)
    if state.size > limit * 1024 * 1024 or is_archive(state.path):
        reason = "archive: found by its name" if state.size <= limit * 1024 * 1024 else f"larger than {limit} MB"
        doc.update(kind=state.path.suffix.lower().lstrip("."), status="warn", message=reason,
                   chunks=[{"loc": {"kind": "file"}, "text": name}])
    else:
        read_document(doc, state.path, ctx)
    SearchIndex.doc_language(doc)
    return doc


def delete_document(con: sqlite3.Connection, name: str) -> None:
    """Delete a document and its passages from an index.

    Args:
        con (sqlite3.Connection): the index.
        name (str): path inside the folder.
    """
    row = con.execute("SELECT id FROM files WHERE path = ?", (name,)).fetchone()
    if row:
        con.execute("DELETE FROM terms WHERE rowid IN (SELECT id FROM passages WHERE file_id = ?)", row)
        con.execute("DELETE FROM passages WHERE file_id = ?", row)
        con.execute("DELETE FROM files WHERE id = ?", row)


def get_name_words(name: str, headings: list[str], lang: str | None) -> list[str]:
    """Index words that name the place of a passage: path of the file and outer headings.

    Args:
        name (str): path inside the folder.
        headings (list[str]): headings above the nearest one.
        lang (str | None): language of the document.
    Returns:
        list[str]: index words, each once.
    """
    words = tokenize(name, lang) + [w for h in headings for w in tokenize(h, lang)]
    return list(dict.fromkeys(words))[:MAX_NAME_WORDS]


def add_document(con: sqlite3.Connection, name: str, state: FileState, sha256: str, doc: dict) -> None:
    """Add a document and its passages to an index.

    Args:
        con (sqlite3.Connection): the index.
        name (str): path inside the folder.
        state (FileState): the file.
        sha256 (str): checksum of the file.
        doc (dict): see read_file.
    """
    file_id = con.execute("INSERT INTO files(path, size, mtime, sha256, kind, status, message, lang) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          (name, state.size, state.mtime, sha256, doc["kind"], doc["status"], doc["message"],
                           doc["lang"])).lastrowid
    lang = None if doc["lang"] == "und" else doc["lang"]
    places: dict[tuple[str, ...], tuple[str, str]] = {}     # headings -> index words of name and heading
    for number, chunk in enumerate(doc["chunks"], 1):
        loc, text = chunk["loc"], chunk["text"].encode("utf-8", "replace").decode("utf-8")
        headings = tuple(loc.get("headings") or ([loc["title"]] if loc.get("title") else ()))
        if headings not in places:
            places[headings] = (" ".join(get_name_words(name, list(headings[:-1]), lang)),
                                " ".join(tokenize(headings[-1], lang)) if headings else "")
        passage = con.execute("INSERT INTO passages(file_id, number, loc, text) VALUES (?, ?, ?, ?)",
                              (file_id, number, json.dumps(loc), text)).lastrowid
        con.execute("INSERT INTO terms(rowid, name, heading, body) VALUES (?, ?, ?, ?)",
                    (passage, *places[headings], " ".join(tokenize(text, lang))))


def update_words(con: sqlite3.Connection) -> None:
    """Write the list of index words with the number of passages of each.

    Args:
        con (sqlite3.Connection): the index.
    """
    con.execute("DELETE FROM words")
    con.execute("INSERT INTO words SELECT term, doc FROM terms_words")


def open_for_update(root: Path, signature: str, rebuild: bool) -> tuple[sqlite3.Connection, bool]:
    """Open the index of a folder for an update, or create it.

    Args:
        root (Path): real path of the folder.
        signature (str): see storage.get_signature.
        rebuild (bool): True starts with an empty index.
    Returns:
        tuple[sqlite3.Connection, bool]: the index, and True when an existing one was replaced.
    """
    exists = storage.get_database_path(root).is_file()
    if exists and not rebuild:
        try:
            con = storage.open_index(root)
            if storage.get_meta(con, "signature") == signature:
                return con, False
            con.close()
        except storage.IndexUnusable:
            pass
    try:
        return storage.create_index(root, signature), exists
    except PermissionError as e:
        raise storage.IndexBusy(f"the index of {root} is in use") from e


def update_index(root: Path, ctx: Context, rebuild: bool = False,
                 progress: Callable[[int, int], None] = lambda done, total: None) -> Summary:
    """Bring the index of a folder up to date, or create it.

    Args:
        root (Path): real path of the folder.
        ctx (Context): settings and OCR engine.
        rebuild (bool): True reads every file again.
        progress (Callable[[int, int], None]): receives files read so far and files to read.
    Returns:
        Summary: what changed and which files could not be read.
    """
    if not root.is_dir():
        raise storage.MissingPath(f"the folder is not there: {root}")
    set_stemming_off(ctx.config.get("stemming_off") or [])
    with storage.open_lock(root):
        con, rebuilt = open_for_update(root, storage.get_signature(ctx.config), rebuild)
        with closing(con):
            files, unnamed = collect_files(root)
            changes = find_changes(con, files, unnamed)
            summary = Summary(removed=len(changes.removed), unnamed=unnamed, rebuilt=rebuilt)
            if changes.has_changes or storage.get_meta(con, "complete") != "1":
                apply_changes(con, files, changes, ctx, summary, progress)
            storage.set_meta(con, "updated", datetime.now().astimezone().isoformat(timespec="seconds"))
            summary.unchanged = len(files) - summary.added - summary.changed
            summary.documents, = con.execute("SELECT count(*) FROM files").fetchone()
            summary.passages, = con.execute("SELECT count(*) FROM passages").fetchone()
            summary.problems = con.execute("SELECT path, message FROM files WHERE status <> 'ok' ORDER BY path").fetchall()
    return summary


def apply_changes(con: sqlite3.Connection, files: dict[str, FileState], changes: Changes, ctx: Context,
                  summary: Summary, progress: Callable[[int, int], None]) -> None:
    """Write the changes of a folder into its index, committed every few seconds.

    Args:
        con (sqlite3.Connection): the index.
        files (dict[str, FileState]): the documents of the folder.
        changes (Changes): what differs.
        ctx (Context): settings and OCR engine.
        summary (Summary): receives the numbers of added and changed files.
        progress (Callable[[int, int], None]): receives files read so far and files to read.
    """
    first = storage.get_meta(con, "complete") != "1"
    storage.set_meta(con, "complete", "0")
    con.execute("BEGIN")
    for name in changes.removed:
        delete_document(con, name)
    known = dict(con.execute("SELECT path, sha256 FROM files"))
    todo, last = changes.added + changes.changed, time.monotonic()
    for done, name in enumerate(todo, 1):
        state = files[name]
        try:
            sha256 = get_sha256(state.path)
            if known.get(name) == sha256:             # same content with another time
                con.execute("UPDATE files SET size = ?, mtime = ? WHERE path = ?", (state.size, state.mtime, name))
                continue
            doc = read_file(name, state, ctx)
        except OSError as e:
            sha256 = ""                               # read again at the next update
            doc = {"kind": "", "status": "error", "message": e.strerror or type(e).__name__, "lang": "und",
                   "chunks": [{"loc": {"kind": "file"}, "text": name}]}
            state = FileState(state.path, -1, 0)
        delete_document(con, name)
        add_document(con, name, state, sha256, doc)
        if name in known:
            summary.changed += 1
        else:
            summary.added += 1
        if time.monotonic() - last > COMMIT_SECONDS:
            con.execute("COMMIT")
            con.execute("BEGIN")
            last = time.monotonic()
        progress(done, len(todo))
    con.execute("COMMIT")
    con.execute("BEGIN")
    if first:
        con.execute("INSERT INTO terms(terms) VALUES ('optimize')")
    update_words(con)
    storage.set_meta(con, "complete", "1")
    con.execute("COMMIT")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
