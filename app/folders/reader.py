"""Text around a place of an indexed document, taken from the index alone."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from ..search import format_location
from .searcher import get_headings
from .storage import MissingPath


@dataclass
class Extract:
    """Part of a document."""
    file: str                                    # path inside the folder
    kind: str
    headings: list[str]
    location: str
    lines: list[tuple[int, str]] = field(default_factory=list)      # line number and text, for documents with lines
    text: str = ""


class NoLines(ValueError):
    """The document has pages, slides or cells; its places are named by passage."""


def get_inner_path(root: Path, document: str) -> str:
    """Path of a document inside the indexed folder.

    Args:
        root (Path): real path of the folder.
        document (str): path inside the folder, or an absolute path below it.
    Returns:
        str: path with "/" as the index holds it.
    """
    path = Path(document)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            try:
                path = path.resolve().relative_to(root)
            except ValueError as e:
                raise MissingPath(f"the document lies outside the folder: {document}") from e
    return path.as_posix()


def read_document_passages(con: sqlite3.Connection, name: str) -> tuple[str, list[tuple[int, dict, str]]]:
    """Load the passages of a document.

    Args:
        con (sqlite3.Connection): the index.
        name (str): path inside the folder.
    Returns:
        tuple[str, list[tuple[int, dict, str]]]: kind, and (number, location, text) per passage.
    """
    row = con.execute("SELECT id, kind FROM files WHERE path = ?", (name,)).fetchone()
    if row is None:
        raise MissingPath(f"the document is not in the index: {name}")
    rows = con.execute("SELECT number, loc, text FROM passages WHERE file_id = ? ORDER BY number", (row[0],))
    return row[1], [(number, json.loads(loc), text) for number, loc, text in rows]


def split_lines(passages: list[tuple[int, dict, str]]) -> list[tuple[int, str]]:
    """Lines of consecutive passages with their numbers; blank lines between passages come back.

    Args:
        passages (list[tuple[int, dict, str]]): see read_document_passages.
    Returns:
        list[tuple[int, str]]: line number and text.
    """
    lines: list[tuple[int, str]] = []
    for _, loc, text in passages:
        if loc.get("continued") and lines:
            lines[-1] = (lines[-1][0], lines[-1][1] + text)
            continue
        if lines:
            lines += [(n, "") for n in range(lines[-1][0] + 1, loc["line"])]
        lines += [(loc["line"] + i, line) for i, line in enumerate(text.split("\n"))]
    return lines


def find_passage(passages: list[tuple[int, dict, str]], line: int | None, number: int | None) -> int:
    """Position of the passage at a line or with a number.

    Args:
        passages (list[tuple[int, dict, str]]): see read_document_passages.
        line (int | None): line of the document.
        number (int | None): number of the passage, used when no line is given.
    Returns:
        int: index in the list.
    """
    if line is None:
        found = [i for i, p in enumerate(passages) if p[0] == number]
    else:
        found = [i for i, p in enumerate(passages) if p[1]["line"] <= line][-1:] or [0]
    if not found:
        raise MissingPath(f"the document has {len(passages)} passages, {number} is not one of them")
    return found[0]


def get_section(passages: list[tuple[int, dict, str]], at: int) -> tuple[int, int]:
    """Range of the passages under the same heading, lower headings included.

    Args:
        passages (list[tuple[int, dict, str]]): see read_document_passages.
        at (int): index of a passage in the section.
    Returns:
        tuple[int, int]: first index and the index behind the last one.
    """
    chain = get_headings(passages[at][1])
    first, last = at, at + 1
    while first > 0 and get_headings(passages[first][1])[:len(chain)] == chain \
            and get_headings(passages[first - 1][1])[:len(chain)] == chain:
        first -= 1
    while last < len(passages) and get_headings(passages[last][1])[:len(chain)] == chain:
        last += 1
    return first, last


def read_extract(con: sqlite3.Connection, name: str, line: int | None = None, number: int | None = None,
                 context: int = 10, section: bool = False) -> Extract:
    """Read the text around a place of a document.

    Args:
        con (sqlite3.Connection): the index.
        name (str): path inside the folder.
        line (int | None): line of the place, for documents with lines.
        number (int | None): number of the passage, for every kind of document.
        context (int): lines before and after the line, or passages before and after the passage.
        section (bool): True reads the whole section of the place.
    Returns:
        Extract: the text with its location.
    """
    kind, passages = read_document_passages(con, name)
    has_lines = all(p[1].get("kind") == "line" and "lines" not in p[1] for p in passages)
    if line is not None and not has_lines:
        raise NoLines(f"{name} has no line numbers; name the place with its passage number")
    at = find_passage(passages, line, number)
    if section:
        first, last = get_section(passages, at)
    elif line is not None:
        first, last = 0, len(passages)
    else:
        first, last = max(0, at - context), at + context + 1
    part = passages[first:last]
    out = Extract(name, kind, get_headings(passages[at][1]), format_location(part[0][1]))
    if has_lines:
        out.lines = split_lines(part)
        if line is not None and not section:
            out.lines = [(n, t) for n, t in out.lines if line - context <= n <= line + context]
        out.location = f"Lines {out.lines[0][0]}-{out.lines[-1][0]}" if out.lines else f"Line {line}"
        out.text = "\n".join(t for _, t in out.lines)
    else:
        out.text = "\n\n".join(t for _, _, t in part)
    return out
