"""Output of the command line: readable text, or JSON with --json.

Text of documents and file names comes from outside. Control characters and invisible marks of
writing direction are taken out of readable output and written as \\uXXXX in JSON, so that a
document cannot control the terminal or disguise its text.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]")


def clean_text(text: str) -> str:
    """Take control characters out of a text; line ends and tabs stay.

    Args:
        text (str): any text.
    Returns:
        str: the text, safe for a terminal.
    """
    return _CONTROL.sub("", text)


def clean_name(text: str) -> str:
    """Make a file name or heading safe for one line of output.

    Args:
        text (str): the name.
    Returns:
        str: the name on a single line.
    """
    return clean_text(text.replace("\n", " ").replace("\t", " "))


def print_json(value: dict) -> None:
    """Print a result as JSON.

    Args:
        value (dict): the result.
    """
    text = json.dumps(value, ensure_ascii=False, indent=1)
    print(_CONTROL.sub(lambda m: f"\\u{ord(m.group()):04x}", text))


def print_result(root: Path, query: str, result, complete: bool, updated: str, as_json: bool) -> None:
    """Print the hits of a search.

    Args:
        root (Path): the folder.
        query (str): the query.
        result (FolderResult): the hits.
        complete (bool): True for an index that holds the whole folder.
        updated (str): time of the last update (ISO 8601).
        as_json (bool): True prints JSON.
    """
    if as_json:
        print_json({"folder": str(root), "query": query, "complete": complete, "updated": updated, "more": result.more,
                    "hits": [{"path": str(root / h.file), "relative_path": h.file, "name": h.file.rsplit("/", 1)[-1],
                              "kind": h.kind, "location": h.location, "line": h.loc.get("line"),
                              "passage_number": h.number, "heading": h.headings[-1] if h.headings else "",
                              "headings": h.headings, "score": h.relevance,
                              "section_words": h.nearby, "missing_words": h.missing,
                              "snippet": h.snippet, "passage": h.text} for h in result.hits]})
        return
    for n, hit in enumerate(result.hits, 1):
        line = f":{hit.loc['line']}" if hit.loc.get("line") else ""
        heading = f"  {' > '.join(map(clean_name, hit.headings))}" if hit.headings else ""
        missing = f"  (without: {', '.join(map(clean_name, hit.missing))})" if hit.missing else ""
        nearby = f"  (elsewhere in the section: {', '.join(map(clean_name, hit.nearby))})" if hit.nearby else ""
        print(f"{n}. {clean_name(hit.file)}{line}  [{hit.relevance}] {clean_name(hit.location)}, passage {hit.number}"
              f"{nearby}{missing}")
        if heading:
            print(f"   {heading.strip()}")
        print("   " + clean_text(hit.snippet).replace("\n", "\n   ") + "\n")
    if result.more:
        print(f"More passages match; --limit shows more than {len(result.hits)}.")


def print_extract(root: Path, extract, as_json: bool) -> None:
    """Print part of a document.

    Args:
        root (Path): the folder.
        extract (Extract): the part.
        as_json (bool): True prints JSON.
    """
    lines = extract.lines
    if as_json:
        print_json({"folder": str(root), "path": str(root / extract.file), "relative_path": extract.file,
                    "kind": extract.kind, "location": extract.location,
                    "first_line": lines[0][0] if lines else None, "last_line": lines[-1][0] if lines else None,
                    "heading": extract.headings[-1] if extract.headings else "", "headings": extract.headings,
                    "text": extract.text})
        return
    print(f"{clean_name(extract.file)}  {clean_name(extract.location)}")
    if extract.headings:
        print(" > ".join(map(clean_name, extract.headings)))
    print()
    if lines:
        width = len(str(lines[-1][0]))
        for number, text in lines:
            print(f"{number:>{width}}  {clean_text(text)}".rstrip())
    else:
        print(clean_text(extract.text))


def print_summary(root: Path, summary, seconds: float, as_json: bool) -> None:
    """Print the result of an update.

    Args:
        root (Path): the folder.
        summary (Summary): what changed.
        seconds (float): duration.
        as_json (bool): True prints JSON.
    """
    if as_json:
        print_json({"folder": str(root), "added": summary.added, "changed": summary.changed, "removed": summary.removed,
                    "unchanged": summary.unchanged, "documents": summary.documents, "passages": summary.passages,
                    "rebuilt": summary.rebuilt, "unnamed": summary.unnamed, "seconds": round(seconds, 1),
                    "problems": [{"relative_path": p, "message": m} for p, m in summary.problems]})
        return
    print(f"{clean_name(str(root))}: {summary.documents} documents, {summary.passages} passages "
          f"({summary.added} added, {summary.changed} changed, {summary.removed} removed, "
          f"{summary.unchanged} unchanged; {seconds:.1f} s)")
    for path, message in summary.problems[:20]:
        print(f"  {clean_name(path)}: {clean_name(message)}")
    if len(summary.problems) > 20:
        print(f"  ... and {len(summary.problems) - 20} more documents with a note; --json lists all of them")
    if summary.unnamed:
        print(f"  {summary.unnamed} files left out: their names are not valid Unicode")


def print_folders(folders: list[dict], as_json: bool) -> None:
    """Print the indexed folders.

    Args:
        folders (list[dict]): see overview.collect_folders.
        as_json (bool): True prints JSON.
    """
    if as_json:
        print_json({"folders": folders})
        return
    for f in folders:
        differs = f" (+{f['added']} ~{f['changed']} -{f['removed']})" if f["state"] == "changed" else ""
        print(f"{clean_name(f['folder'])}\n  {f['state']}{differs}, {f['documents']} documents, {f['passages']} passages, "
              f"updated {f['updated'] or 'never'}, {f['index_bytes'] / 1e6:.1f} MB")


def print_removed(root: Path, as_json: bool) -> None:
    """Print that the index of a folder was deleted.

    Args:
        root (Path): the folder.
        as_json (bool): True prints JSON.
    """
    if as_json:
        print_json({"folder": str(root), "removed": True})
    else:
        print(f"Index deleted: {clean_name(str(root))}")
