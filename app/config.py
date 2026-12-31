"""Paths and settings of Advanced Ctrl+F.

All data lives next to the program (portable):
    config/config.json   settings
    data/documents/      copies of the added documents
    data/index/          one JSON per document (text + locations)
    data/tessdata/       OCR language packs
    data/models/meaning/ model for search by meaning (optional download)
    data/folders/        folder indexes of the command line
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
CONFIG_FILE = CONFIG_DIR / "config.json"
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "documents"
INDEX_DIR = DATA_DIR / "index"
TESSDATA_DIR = DATA_DIR / "tessdata"
MEANING_DIR = DATA_DIR / "models" / "meaning"
FOLDERS_DIR = DATA_DIR / "folders"
LOG_FILE = DATA_DIR / "advanced_ctrl_f.log"

DEFAULTS: dict = {
    "ocr_enabled": True,          # read scanned pages / images via OCR
    "ocr_all_images": True,       # also OCR every image inside PDFs and Office files (slower)
    "ocr_dpi": 300,
    "ocr_min_chars": 25,          # less text on a page -> OCR
    "ocr_download_declined": False,
    "ocr_first_start_asked": False,  # the download question is asked once on the first start
    "tessdata_url": "https://github.com/tesseract-ocr/tessdata_fast/raw/87416418657359cb625c412a48b6e1d6d41c29bd/{lang}.traineddata",
    "meaning_enabled": True,      # search by meaning when the model is installed
    "meaning_url": "https://huggingface.co/minishlab/potion-multilingual-128M/resolve/73908c3438cf03b6a01bcb9611d62b23d0726f08/{file}",
    "stemming_off": [],           # languages (ISO codes) whose words are not reduced to their stem
    "auto_update": True,          # look for new versions once a day, install them and restart
    "last_update_check": "",      # ISO time of the last automatic check
    "update_notice": "",          # "1.4.0>1.5.0" after an update, shown once after the restart
    "skip_version": "",           # version the user chose to skip
    "python_version": "",         # Python version of the last start (reports a switch once)
    "python_skip_version": "",    # Python version the user chose to skip
    "max_file_mb": 500,
    "max_results": 300,
    "one_hit_per_doc": False,
    "cli_results": 20,            # command line: hits per search
    "cli_context": 10,            # command line: lines or passages shown around a place
    "pdf_viewer": "",             # optional: path to a preferred PDF viewer
    "window": {},
}


def ensure_dirs() -> None:
    for d in (CONFIG_DIR, DOCS_DIR, INDEX_DIR, TESSDATA_DIR):
        d.mkdir(parents=True, exist_ok=True)
    private(DATA_DIR, CONFIG_DIR)


def private(*dirs: Path) -> None:
    """Copies of documents, their text and the settings are readable by this user only
    (macOS/Linux; on Windows the program folder normally lies in the user's own profile)."""
    if os.name == "nt":
        return
    for d in dirs:
        try:
            st = d.stat()
            if st.st_uid == os.getuid() and st.st_mode & 0o077:
                os.chmod(d, 0o700)
        except OSError:
            pass


def atomic_write_text(path: Path, text: str) -> None:
    """Write to a temp file first, then rename (no half-written JSON after a crash)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# Download addresses saved by older versions (branch "main" - content could change)
_UNPINNED = {
    "tessdata_url": "https://github.com/tesseract-ocr/tessdata_fast/raw/main/{lang}.traineddata",
    "meaning_url": "https://huggingface.co/minishlab/potion-multilingual-128M/resolve/main/{file}",
}


class Config(dict):
    def __init__(self) -> None:
        super().__init__(DEFAULTS)
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.update({k: v for k, v in data.items() if k in DEFAULTS})
                for key, old in _UNPINNED.items():   # addresses of a moving branch -> pinned version
                    if self.get(key) == old:
                        self[key] = DEFAULTS[key]
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        atomic_write_text(CONFIG_FILE, json.dumps(self, indent=2, ensure_ascii=False))
