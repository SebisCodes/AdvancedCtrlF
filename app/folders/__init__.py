"""Folder indexes on disk, used by the command line.

Every indexed folder has a SQLite database of its own (full-text search with FTS5). A search
opens the database of exactly one folder, so its hits come from that folder alone. The document
list of the window (data/documents/, data/index/) is a separate store.

    storage.py   database files: names, schema, lock, list, removal
    indexer.py   reads added and changed files, drops removed ones
    searcher.py  finds and ranks passages
    reader.py    text around a place of an indexed document
"""
