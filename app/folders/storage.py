"""Database files of the folder indexes: one SQLite file per folder.

The file name is a hash of the folder's real path; the path itself is stored inside and
compared on opening.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing, contextmanager
from importlib import metadata
from pathlib import Path

from .. import config as cfg

SCHEMA = 1
DATA_VARIABLE = "ADVANCED_CTRL_F_DATA"     # environment variable with another place for the indexes
_SUFFIX = ".sqlite"
_TABLES = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE files(id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
                   sha256 TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL,
                   lang TEXT NOT NULL);
CREATE TABLE passages(id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, number INTEGER NOT NULL,
                      loc TEXT NOT NULL, text TEXT NOT NULL);
CREATE UNIQUE INDEX passages_of_file ON passages(file_id, number);
CREATE TABLE words(word TEXT PRIMARY KEY, passages INTEGER NOT NULL) WITHOUT ROWID;
"""
# Index words are stored already normalized; the tokenizer only separates them at spaces.
_TERMS = """CREATE VIRTUAL TABLE terms USING fts5(name, heading, body{options},
            tokenize="unicode61 remove_diacritics 0 categories 'L* N* M* Co'")"""


class FolderError(Exception):
    """A problem with a folder index that is reported to the caller."""


class UnknownFolder(FolderError):
    """The folder has no index."""


class MissingPath(FolderError):
    """A folder or document is not there."""


class IndexBusy(FolderError):
    """Another process is changing the same index."""


class IndexUnusable(FolderError):
    """The database is damaged or was written by another version."""


def get_folders_dir() -> Path:
    """Place of the index databases.

    Returns:
        Path: the folder named by ADVANCED_CTRL_F_DATA, otherwise data/folders/ of the program.
    """
    return Path(os.environ.get(DATA_VARIABLE) or cfg.FOLDERS_DIR)


def get_root(folder: str) -> Path:
    """Real path of a folder given by the caller.

    Args:
        folder (str): absolute or relative path.
    Returns:
        Path: absolute path with links resolved.
    """
    if not folder.strip() or "\0" in folder:
        raise UnknownFolder("the folder name is empty")
    root = Path(folder).resolve()
    try:
        str(root).encode("utf-8")
    except UnicodeEncodeError as e:
        raise UnknownFolder("the folder name is not valid Unicode") from e
    return root


def get_database_path(root: Path) -> Path:
    """Database file of a folder.

    Args:
        root (Path): real path of the folder.
    Returns:
        Path: the file, whether it exists or not.
    """
    return get_folders_dir() / (hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:32] + _SUFFIX)


def get_signature(config: dict) -> str:
    """Everything that shapes the index words; an index is built anew when it changes.

    Args:
        config (dict): settings of the program.
    Returns:
        str: schema, version of the stemmers and languages without stemming.
    """
    try:
        stemmer = metadata.version("snowballstemmer")
    except metadata.PackageNotFoundError:
        stemmer = "none"
    return f"{SCHEMA}|{stemmer}|{','.join(sorted(config.get('stemming_off') or []))}"


def connect_database(path: Path, create: bool = False) -> sqlite3.Connection:
    """Open a database file.

    Args:
        path (Path): the file.
        create (bool): True creates a missing file.
    Returns:
        sqlite3.Connection: connection in autocommit mode.
    """
    con = sqlite3.connect(f"{path.absolute().as_uri()}?mode={'rwc' if create else 'rw'}", uri=True, timeout=15,
                          isolation_level=None)
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA cache_size=-32768")      # 32 MB
    except sqlite3.DatabaseError:                    # a damaged file is released, so that it can be replaced
        con.close()
        raise
    return con


def get_meta(con: sqlite3.Connection, key: str, default: str = "") -> str:
    """Read one property of an index.

    Args:
        con (sqlite3.Connection): the index.
        key (str): name of the property.
        default (str): value of a property that is not set.
    Returns:
        str: the value.
    """
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    """Write one property of an index.

    Args:
        con (sqlite3.Connection): the index.
        key (str): name of the property.
        value (str): the value.
    """
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def open_index(root: Path) -> sqlite3.Connection:
    """Open the existing index of a folder.

    Args:
        root (Path): real path of the folder.
    Returns:
        sqlite3.Connection: the index, checked to belong to this folder and this schema.
    """
    path = get_database_path(root)
    if not path.is_file():
        raise UnknownFolder(f"the folder is not indexed: {root}")
    con = None
    try:
        con = connect_database(path)
        owner, schema = get_meta(con, "root"), get_meta(con, "schema")
    except sqlite3.DatabaseError as e:
        if con is not None:
            con.close()
        raise IndexUnusable(f"the index of {root} cannot be read ({e})") from e
    if owner != str(root) or schema != str(SCHEMA):
        con.close()
        raise IndexUnusable(f"the index of {root} was written by another version of the program")
    return con


def open_snapshot(root: Path) -> sqlite3.Connection:
    """Open the index of a folder for reading, as it stands at the first read.

    An update that commits meanwhile stays invisible to this connection.

    Args:
        root (Path): real path of the folder.
    Returns:
        sqlite3.Connection: the index inside a read transaction that ends with the connection.
    """
    con = open_index(root)
    con.execute("BEGIN")
    return con


def create_index(root: Path, signature: str) -> sqlite3.Connection:
    """Create an empty index for a folder and replace an existing one.

    Args:
        root (Path): real path of the folder.
        signature (str): see get_signature.
    Returns:
        sqlite3.Connection: the empty index.
    """
    path = get_database_path(root)
    delete_database(path)
    con = connect_database(path, create=True)
    con.execute("PRAGMA journal_mode=WAL")           # searches go on while the index is updated
    con.execute("BEGIN")
    for statement in _TABLES.split(";"):
        con.execute(statement)
    try:
        options = ", content='', contentless_delete=1" if sqlite3.sqlite_version_info >= (3, 43) else ""
        con.execute(_TERMS.format(options=options))
    except sqlite3.OperationalError as e:
        con.close()
        delete_database(path)
        raise IndexUnusable(f"this Python has no SQLite full-text search ({e})") from e
    con.execute("CREATE VIRTUAL TABLE terms_words USING fts5vocab(terms, 'row')")
    for key, value in (("root", str(root)), ("schema", str(SCHEMA)), ("signature", signature), ("complete", "0")):
        set_meta(con, key, value)
    con.execute("COMMIT")
    return con


def delete_database(path: Path) -> None:
    """Delete a database file together with the files SQLite keeps next to it.

    Args:
        path (Path): the database file.
    """
    for name in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        name.unlink(missing_ok=True)


@contextmanager
def open_lock(root: Path):
    """Hold the right to change the index of a folder; the system frees it when the process ends.

    Args:
        root (Path): real path of the folder.
    Returns:
        ContextManager[None]: the lock is held inside the with block.
    """
    base = get_folders_dir()
    base.mkdir(parents=True, exist_ok=True)
    cfg.private(base)
    with closing(sqlite3.connect(get_database_path(root).with_suffix(".lock"), timeout=0, isolation_level=None)) as con:
        try:
            con.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            raise IndexBusy(f"the index of {root} is being changed by another process") from e
        yield


def find_roots() -> list[Path]:
    """Folders that have an index.

    Returns:
        list[Path]: real paths in alphabetical order; unreadable databases are left out.
    """
    roots = []
    base = get_folders_dir()
    for path in base.glob("*" + _SUFFIX) if base.is_dir() else ():
        try:
            with closing(connect_database(path)) as con:
                root = Path(get_meta(con, "root"))
        except sqlite3.DatabaseError:
            continue
        if get_database_path(root) == path:
            roots.append(root)
    return sorted(roots)


def remove_index(root: Path) -> None:
    """Delete the index of a folder; the folder itself stays as it is.

    Args:
        root (Path): real path of the folder.
    """
    path = get_database_path(root)
    if not path.is_file():
        raise UnknownFolder(f"the folder is not indexed: {root}")
    with open_lock(root):
        try:
            delete_database(path)
        except PermissionError as e:
            raise IndexBusy(f"the index of {root} is in use") from e
