"""Command line of Advanced Ctrl+F. Called by advanced-ctrl-f / advanced-ctrl-f.cmd as
`python -I advanced_ctrl_f_cli.py`; the window has its own entry point, advanced_ctrl_f.py.

-I (isolated mode) ignores PYTHONPATH, user site-packages and the current directory;
therefore only the program's own folder is added to sys.path explicitly.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
