"""Command line of Advanced Ctrl+F: index folders and search them, for scripts and AI agents.

Results go to stdout, messages to stderr. Exit codes:
    0  done; a search found something
    1  a search found nothing
    2  wrong arguments, or a query without a searchable word
    3  the folder is not indexed
    4  a folder or document is not there
    5  another process is changing the index
    6  the index is damaged or from another version; "index" builds it anew
    7  the program is not set up (packages or full-text search are missing)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from functools import partial

EXIT_OK, EXIT_NOTHING, EXIT_USAGE, EXIT_UNKNOWN, EXIT_MISSING, EXIT_BUSY, EXIT_UNUSABLE, EXIT_SETUP = range(8)
EXIT_INTERRUPTED = 130


def print_message(text: str) -> None:
    """Print a message to stderr.

    Args:
        text (str): the message.
    """
    from .output import clean_text
    print(f"advanced-ctrl-f: {clean_text(text)}", file=sys.stderr, flush=True)


def parse_number(text: str, lowest: int = 1, highest: int = 10_000) -> int:
    """Read a whole number from the command line.

    Args:
        text (str): the argument.
        lowest (int): smallest number accepted.
        highest (int): largest number accepted.
    Returns:
        int: the number.
    """
    if not text.isascii() or not text.isdigit() or len(text) > 12 or not lowest <= int(text) <= highest:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from {lowest} to {highest}")
    return int(text)


def build_parser(config: dict) -> argparse.ArgumentParser:
    """Describe the commands and their arguments.

    Args:
        config (dict): settings of the program with the preset numbers.
    Returns:
        argparse.ArgumentParser: the parser.
    """
    from .. import __version__
    parser = argparse.ArgumentParser(
        prog="advanced-ctrl-f", description="Index folders and search each of them on its own.", allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="exit codes:" + __doc__.split("Exit codes:")[1].rstrip())
    parser.add_argument("--version", action="version", version=f"Advanced Ctrl+F {__version__}")
    parser.add_argument("--data", metavar="DIR", help="place of the indexes (default: $ADVANCED_CTRL_F_DATA, "
                                                      "otherwise data/folders/ in the program folder)")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add_command(name: str, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text, allow_abbrev=False)
        command.add_argument("--json", action="store_true", help="print the result as JSON")
        return command

    index = add_command("index", "Index a folder with its subfolders, or bring its index up to date.")
    index.add_argument("folder")
    index.add_argument("--rebuild", action="store_true", help="read every file again")

    search = add_command("search", "Search one indexed folder.")
    search.add_argument("folder", help="an indexed folder; hits come from it alone")
    search.add_argument("query", help='words, "exact phrase", -word, prefix*, type:md,pdf, file:name, folder:name '
                                      "- all as one argument")
    search.add_argument("--limit", type=parse_number, default=str(config["cli_results"]), metavar="N",
                        help="largest number of hits (default: %(default)s)")
    search.add_argument("--one-per-file", action="store_true", help="only the best hit of every document")

    show = add_command("show", "Show the text around a place of an indexed document.")
    show.add_argument("folder")
    show.add_argument("document", help="path inside the folder, or absolute path")
    parse_place = partial(parse_number, highest=10 ** 9)
    place = show.add_mutually_exclusive_group(required=True)
    place.add_argument("--line", type=parse_place, metavar="N", help="line, for text documents")
    place.add_argument("--passage", type=parse_place, metavar="N", help="passage number of a hit, for every document")
    show.add_argument("--context", type=partial(parse_number, lowest=0), default=str(config["cli_context"]), metavar="N",
                      help="lines (with --line) or passages (with --passage) before and after (default: %(default)s)")
    show.add_argument("--section", action="store_true", help="the whole section under the heading of the place")

    add_command("list", "List the indexed folders with their documents and state.")
    add_command("remove", "Delete the index of a folder; the folder itself stays.").add_argument("folder")
    return parser


class Progress:
    """Prints the progress of an update to stderr every few seconds."""
    SECONDS = 10

    def __init__(self) -> None:
        """Start the clock."""
        self.last = time.monotonic()

    def __call__(self, done: int, total: int) -> None:
        """Receive the progress.

        Args:
            done (int): files read so far.
            total (int): files to read.
        """
        if time.monotonic() - self.last >= self.SECONDS:
            self.last = time.monotonic()
            print_message(f"{done} of {total} files read")


def run_index(args: argparse.Namespace, config: dict) -> int:
    """Carry out the command "index".

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    from .. import config as cfg
    from ..extractors import Context
    from ..folders import indexer, storage
    from ..ocr import OcrEngine
    from . import output
    start = time.monotonic()
    root = storage.get_root(args.folder)
    context = Context(config, OcrEngine(cfg.TESSDATA_DIR, config["ocr_dpi"]))
    summary = indexer.update_index(root, context, args.rebuild, Progress())
    output.print_summary(root, summary, time.monotonic() - start, args.json)
    return EXIT_OK


def run_search(args: argparse.Namespace, config: dict) -> int:
    """Carry out the command "search".

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    from contextlib import closing
    from ..folders import searcher, storage
    from ..search import set_stemming_off
    from . import output
    root = storage.get_root(args.folder)
    set_stemming_off(config["stemming_off"])
    with closing(storage.open_snapshot(root)) as con:
        complete = storage.get_meta(con, "complete") == "1"
        if not complete:
            print_message('the index is incomplete, hits may be missing - run "index" for this folder')
        elif storage.get_meta(con, "signature") != storage.get_signature(config):
            print_message('the word forms of the index are outdated - run "index" for this folder')
        result = searcher.search_index(con, args.query, args.limit, args.one_per_file)
        updated = storage.get_meta(con, "updated")
    for word, used in result.similar.items():
        print_message(f'"{word}" is not in the index, similar words were used: {", ".join(used)}')
    output.print_result(root, args.query, result, complete, updated, args.json)
    return EXIT_OK if result.hits else EXIT_NOTHING


def run_show(args: argparse.Namespace, config: dict) -> int:
    """Carry out the command "show".

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    from contextlib import closing
    from ..folders import reader, storage
    from . import output
    root = storage.get_root(args.folder)
    with closing(storage.open_snapshot(root)) as con:
        extract = reader.read_extract(con, reader.get_inner_path(root, args.document), args.line, args.passage,
                                      args.context, args.section)
    output.print_extract(root, extract, args.json)
    return EXIT_OK


def run_list(args: argparse.Namespace, config: dict) -> int:
    """Carry out the command "list".

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    from ..folders import overview
    from . import output
    output.print_folders(overview.collect_folders(config), args.json)
    return EXIT_OK


def run_remove(args: argparse.Namespace, config: dict) -> int:
    """Carry out the command "remove".

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    from ..folders import storage
    from . import output
    root = storage.get_root(args.folder)
    storage.remove_index(root)
    output.print_removed(root, args.json)
    return EXIT_OK


def run_command(args: argparse.Namespace, config: dict) -> int:
    """Carry out a command and turn its errors into messages and exit codes.

    Args:
        args (argparse.Namespace): arguments.
        config (dict): settings of the program.
    Returns:
        int: exit code.
    """
    import sqlite3
    from ..folders import reader, searcher, storage
    commands = {"index": run_index, "search": run_search, "show": run_show, "list": run_list, "remove": run_remove}
    codes = {storage.UnknownFolder: EXIT_UNKNOWN, storage.MissingPath: EXIT_MISSING, storage.IndexBusy: EXIT_BUSY,
             storage.IndexUnusable: EXIT_UNUSABLE, searcher.EmptyQuery: EXIT_USAGE, reader.NoLines: EXIT_USAGE}
    try:
        return commands[args.command](args, config)
    except tuple(codes) as e:
        hint = ' - index it with "index"' if isinstance(e, storage.UnknownFolder) else ""
        print_message(f"{e}{hint}")
        return codes[type(e)]
    except sqlite3.DatabaseError as e:
        busy = isinstance(e, sqlite3.OperationalError) and "locked" in str(e)
        print_message("the index is in use" if busy else f'the index cannot be read ({e}) - build it anew with "index --rebuild"')
        return EXIT_BUSY if busy else EXIT_UNUSABLE


def main(argv: list[str] | None = None) -> int:
    """Start the command line.

    Args:
        argv (list[str] | None): arguments; None takes those of the process.
    Returns:
        int: exit code.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")         # numpy: a short process works in one thread
    logging.getLogger().addHandler(logging.NullHandler())      # problems are reported per document
    from ..config import Config
    config = Config()
    args = build_parser(config).parse_args(argv)
    if args.data:
        os.environ["ADVANCED_CTRL_F_DATA"] = args.data
    try:
        code = run_command(args, config)
        sys.stdout.flush()
        return code
    except ImportError as e:
        print_message(f"a package is missing ({e.name}) - set the program up with start.sh --setup (Windows: start.cmd setup)")
        return EXIT_SETUP
    except BrokenPipeError:                                    # the reader of stdout has enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK
    except KeyboardInterrupt:
        print_message("interrupted")
        return EXIT_INTERRUPTED
