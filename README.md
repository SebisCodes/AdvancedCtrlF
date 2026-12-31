# Advanced Ctrl+F

**Ctrl+F for many documents at once.** Drop files into the window, type what you are looking for, and get the
best matching passages ranked in a table – with page / slide / line / cell, a highlighted preview, and
"open at hit".

- Works on **Windows, macOS and Linux**, fully portable (everything lives in the program folder)
- Ships its own launcher that finds – or automatically downloads – a local Python
- A **command line** for scripts and AI agents: index a folder once, search it in under a second ([below](#command-line))
- No admin rights, no installer, no background services; network access only for the first-start setup, the
  downloads you choose and a daily update check (*Menu → Automatic updates* switches it off)

## Quick start

| System  | Run           | Notes                                              |
|---------|---------------|----------------------------------------------------|
| Windows | `start.cmd`   | `start.cmd debug` keeps a console open for errors  |
| macOS   | `start.command` (double-click in Finder) | first time: right-click → *Open* → *Open* (unsigned script) |
| Linux   | `./start.sh`  | `./start.sh --setup` only prepares Python/packages |

The first start prepares Python and installs the required packages (a few minutes, ~260 MB). Later starts are instant.

### How the launcher finds Python

1. `PYTHON_BIN` – set it at the top of the launcher (or as environment variable) to use a specific interpreter
2. a Python inside the `python/` subfolder
3. an **archive** in `python/` – `.zip`, `.tar.gz`, `.tgz`, `.tar.xz` (Linux also `.deb`; Windows also an official
   `python-*.exe` installer) – is extracted/installed automatically and used. The Windows *embeddable* ZIP from
   python.org works too: pip is set up automatically (official wheel from PyPI, SHA256-verified)
4. otherwise the **latest stable CPython** is downloaded and verified:
   - **Windows:** the official build of the Python Software Foundation (NuGet package `python`) – SHA512 checked
     against the NuGet catalog and `python.exe` must carry a valid PSF code signature, so Smart App Control and
     Defender do not block it
   - **Linux and macOS** (Intel and Apple Silicon): [python-build-standalone](https://github.com/astral-sh/python-build-standalone),
     SHA256 checked against the published checksums
5. last resort: the system Python, inside a dedicated venv in `python/venv`

If a Python in `python/` cannot be started (for example because Windows blocks it), the Windows launcher sets it
aside as `python/_blocked` and downloads the signed official build instead.

**macOS:** the current Qt (PySide6) needs **macOS 14 Sonoma or newer**. On older versions set `PY_VERSION=3.12` in
`start.sh` so that an older PySide6 can be installed.

Set `PY_VERSION=3.13` in the launcher to pin a version. Without it the launcher takes the newest stable Python,
but never one newer than `# python-max` in `requirements.txt` (the newest series all packages have prebuilt
wheels for). Packages from `requirements.txt` are installed in exactly the listed versions, as prebuilt wheels
only (nothing is compiled), and only re-installed when `requirements.txt` changes.

For maintainers: the allowed version ranges are in `requirements.in`; `python -I tools/lock_deps.py` resolves
them and writes `requirements.txt` with exact versions and the SHA-256 of every wheel for Windows, Linux and
macOS. Test and commit both files.

## Supported files

| Type | Location shown |
|------|----------------|
| PDF, XPS – incl. **OCR** for scanned pages with automatic **language** detection | page, line |
| Word (`.docx`, `.docm`) – paragraphs, tables, headers/footers, footnotes, comments, image alt texts, captions | page (approx.) |
| PowerPoint (`.pptx`) – text, tables, speaker notes, **image captions** and alt texts | slide |
| Excel (`.xlsx`, `.xls`), OpenDocument spreadsheet (`.ods`) | sheet + cell, e.g. `Sales!B7` |
| OpenDocument text / presentation (`.odt`, `.odp`) | paragraph / slide |
| CSV, TSV | line + column |
| HTML, XML, RTF, e-mail (`.eml`, `.mht`), EPUB, Markdown, JSON, source code, plain text | line / chapter |
| Images (`.png`, `.jpg`, `.tif`, …) via OCR | page |
| ZIP / TAR archives – every file inside is added individually | – |

**Any other file** can be added too: binaries (programs, databases, fonts, media …) are searchable by their file
name and by readable text strings inside; every file is at least found by its name. Jupyter notebooks are read cell
by cell (`Cell 3 · Code`).

**Repositories:** a folder that is a Git repository is added exactly as Git sees it (`.gitignore` respected, needs
`git` installed); otherwise `.git`, `node_modules`, virtual environments and caches are skipped. Public **GitHub**
repositories can be added directly – *Menu → Add from link / GitHub repository* or drag the link from the browser:
`https://github.com/owner/repo` (default branch), `…/tree/branch/folder` (one branch or folder) or `…/blob/…` (one
file). Any other `https://` link to a file works as well. Hits show up as `owner/repo › path/file.py`;
`file:repo` restricts the search to it.

Legacy binary formats (`.doc`, `.ppt`) are converted with LibreOffice if it is installed, otherwise their raw text
is indexed. 
**Images inside documents are read with OCR as well** (on by default, menu → *Always OCR all images inside
documents*): pictures in PDFs, Word, PowerPoint, Excel and OpenDocument files – screenshots, diagrams, scanned
notes – are extracted and recognised, and the hit points to the page, slide or cell where the picture sits
(e.g. `Slide 4 · Image (OCR)`, `Sales!D5 · Image (OCR)`). PDF text layers are kept as they are; scanned pages
are recognised as a whole. Tiny images such as icons are skipped and a picture that appears several times
(like a logo on every slide) is read and listed only once.

**OCR** does not need a separate Tesseract installation: PyMuPDF ships the engine, only **language packs** are
needed. *Menu → Languages and packs* lists 51 packs for 50 languages – Latin script (English, German, French, Spanish, Italian,
Portuguese, Catalan, Dutch, Afrikaans, Polish, Czech, Slovak, Slovenian, Croatian, Swedish, Danish, Norwegian,
Finnish, Estonian, Latvian, Lithuanian, Hungarian, Romanian, Turkish, Indonesian, Vietnamese), Russian, Ukrainian,
Bulgarian, Greek, Arabic, Persian, Urdu, Hebrew, Hindi, Marathi, Nepali, Bengali, Punjabi, Gujarati, Odia, Tamil,
Telugu, Kannada, Malayalam, Sinhala, Thai, Japanese, Korean and Chinese (one pack each for simplified and traditional). Tick the ones you
need, untick to delete them. On the **first start** this dialog opens with English, German and the system language
preselected. Packs from an existing Tesseract installation are copied instead of downloaded.

The **language of every document is detected automatically**: first the writing system, then – for scripts that
several languages share – common short words and typical letters, weighted by how specific they are to a language.
The first OCR pages are read with up to 4 installed packs, then only with the detected language – more accurate and
faster.

## Searching

Case, accents and umlauts (*Größe = Groesse = Grosse*), **word forms in the language of each document**
(*contract / contracts*, *Vertrag / Verträge*, *contrat / contrats*, *договор / договора* – Snowball stemmers for
28 languages, switchable per language in *Menu → Languages and packs*), typos (*warrenty*) and parts of compound
words (*vertrag* finds *Arbeitsvertrag*) are handled automatically. Chinese, Japanese, Korean and Thai, which are
written without spaces between words, are indexed as overlapping pairs of characters, so any word inside a sentence
is found.

**Search by meaning** (optional, *Menu → Languages and packs → Install*, about 530 MB download, 140 MB on disk) finds
passages that mean the same as the search words even if they use other words – *notice period* also finds
*terminate the contract with three months' notice*, *car* also finds *Fahrzeug*. Every passage gets vectors from a
multilingual model with fixed vectors per word piece (Model2Vec *potion-multilingual-128M*, MIT licence, 100+
languages); no neural network runs while searching and nothing leaves the computer. The more of the search words a
passage contains, the more the normal word search decides the order; if no passage contains all of them, the
meaning counts more. Hits found by meaning alone have the closest words in their best sentence highlighted, and the
tooltip of the relevance bar shows the similarity.

Ranking uses BM25 per passage plus boosts for: all search words present, words close to each other, words in the
same order as typed, and exact phrases.

| Input             | Meaning                                  |
|-------------------|------------------------------------------|
| `"three months"`  | exact phrase                             |
| `-draft`          | exclude passages containing the word     |
| `warrant*`        | word prefix                              |
| `type:pdf,docx`   | only these file types                    |
| `file:report`     | only files whose name contains "report"  |
| `folder:contracts`| only documents in a folder whose path contains "contracts" |

**Search in one folder:** the document list on the left shows the added documents as a folder tree (also folders
inside ZIP archives and repositories). **Click a folder** and only that folder and its subfolders are searched; the
list *All folders* next to the search field shows the current choice and switches back to everything. Right-click a
folder to re-read or remove it as a whole.

**Double-click** a hit to open the document at the hit: PDFs on the right page (SumatraPDF, Acrobat, Okular,
Evince, zathura, … or a browser), web pages in the browser scrolled to the hit, text files at the right line
(VS Code, Notepad++, Kate, gedit, …), everything else in its default application. The built-in page view renders
PDF and image pages with the hits highlighted.

> **Tip (Windows):** keep the program folder outside of OneDrive/Dropbox. Python and its packages are several
> thousand files – syncing them is slow and triggers OneDrive's "delete these items?" prompts.

Hits in Markdown files belong to one section each, and the heading above a passage counts in the search.

## Command line

`advanced-ctrl-f` (Windows: `advanced-ctrl-f.cmd`) in the program folder searches folders from a terminal, a script or
an AI agent - without a window and without a display. It uses the Python that the launcher prepared; if there is none
yet, the first call prepares it.

```
./advanced-ctrl-f index  ~/contracts                                 # create the index, or bring it up to date
./advanced-ctrl-f search ~/contracts 'notice period' --limit 5       # search this folder
./advanced-ctrl-f search ~/contracts '"three months" type:pdf' --json
./advanced-ctrl-f show   ~/contracts 2024/lease.md --line 120 --section
./advanced-ctrl-f list                                               # indexed folders, documents, state
./advanced-ctrl-f remove ~/contracts                                 # delete the index; the folder stays
```

- **One folder per search.** The folder is a required argument and must be an indexed folder itself. Every folder has
  an index file of its own, so a hit from another folder is impossible. An unknown folder is an error (exit code 3).
- **Updates** read only added and changed files (by size and time) and drop removed ones. An interrupted update goes on
  where it stopped; until then a search says that the index is incomplete. Searches work during an update.
- **Queries** use the language of the table above, as **one** argument. Phrases need their double quotes to reach the
  program: `'"three months"'` in macOS and Linux shells, `"\"three months\""` in the Windows command prompt. A query that
  begins with `-` stands behind `--`. A number such as `573c` matches exactly.
- **Ranking:** sections with all words first, headings count most, then closeness and order of the words. Passages with
  only some of the words follow and say which ones are missing.
- **`show`** prints the lines around a line (`--context N`), the whole section (`--section`), or the passages around a
  passage number (`--passage N`) for documents without lines.
- The files are read like in the window (OCR included, with the language packs installed there). Archives are found by
  their name; their contents stay packed.

Results go to stdout, messages to stderr. `--json` prints JSON:

| Command | Fields |
|---------|--------|
| `search` | `folder`, `query`, `complete`, `updated`, `more`, `hits[]`: `path`, `relative_path`, `name`, `kind`, `location`, `line`, `passage_number`, `heading`, `headings[]`, `score` (1-100, relative to the best hit), `section_words[]` (found elsewhere in the section), `missing_words[]`, `snippet`, `passage` |
| `show`   | `folder`, `path`, `relative_path`, `kind`, `location`, `first_line`, `last_line`, `heading`, `headings[]`, `text` |
| `index`  | `folder`, `added`, `changed`, `removed`, `unchanged`, `documents`, `passages`, `rebuilt`, `unnamed`, `seconds`, `problems[]` |
| `list`   | `folders[]`: `folder`, `state` (`current`, `changed`, `missing`, `incomplete`, `outdated`, `damaged`), `documents`, `passages`, `added`, `changed`, `removed`, `updated`, `index_bytes` |

| Exit code | Meaning |
|-----------|---------|
| 0 / 1 | done, found something / found nothing |
| 2 | wrong arguments, or a query without a searchable word |
| 3 | the folder is not indexed |
| 4 | a folder or document is not there |
| 5 | another process is changing the index |
| 6 | the index is damaged or from another version - `index` builds it anew |
| 7 | the program is not set up |

The indexes lie in `data/folders/`, apart from the document list of the window; `--data DIR` or the environment variable
`ADVANCED_CTRL_F_DATA` names another place. They contain the text of the documents. `config/config.json` holds the
presets `cli_results` (hits per search) and `cli_context` (lines shown around a place).

As a measure: 6,167 Markdown files (190 MB) are indexed in about a minute with 200 MB of memory; a search takes 0.1 to
0.9 seconds with about 70 MB; the index takes 450 MB on disk.

### Skill for AI agents (optional)

`skill/advanced-ctrl-f/SKILL.md` teaches an AI agent such as Claude Code when and how to use the command line. The
launcher and the program leave it uninstalled. To install it for your user, link or copy the folder into the skill folder
of the agent, and put the command on the PATH:

```
mkdir -p ~/.claude/skills ~/.local/bin
ln -s "$PWD/skill/advanced-ctrl-f" ~/.claude/skills/advanced-ctrl-f
ln -s "$PWD/advanced-ctrl-f" ~/.local/bin/advanced-ctrl-f
```

On Windows copy `skill\advanced-ctrl-f` to `%USERPROFILE%\.claude\skills\` and add the program folder to the PATH.
To uninstall it, delete these links or copies.

## Troubleshooting

- **⚙ Menu → Copy diagnostics** copies versions, OCR status, documents that could not be read and the last log
  lines to the clipboard – paste it into a message to whoever helps you (contains file names and paths, no
  document contents).
- `data/advanced_ctrl_f.log` – application log: every document read (with OCR counts and problems), opened
  applications, errors with tracebacks. *Menu → Open log file* opens it.
- `data/setup.log` – launcher log: which Python was found or downloaded, checksum/signature checks, package
  installation (pip output) and the exact error if the start fails.
- `start.cmd debug` keeps the console window open on Windows.
- **Yellow dot "…not read: OCR language data missing"** – the OCR data was not downloaded (declined or blocked by a
  proxy/firewall). Use *Menu → Languages and packs*; affected documents are re-read automatically afterwards.
  Without internet access, copy the `<pack>.traineddata` files (from
  [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast)) into `data/tessdata/` and restart.

## Updates

Once a day, a few seconds after the start, Advanced Ctrl+F looks in the background for a new version
(*Menu → Automatic updates* switches this off; *Menu → Check for updates now* looks immediately). A new
version is downloaded and checked, then you choose: **Restart and update now** (also after a 10-second
countdown), **Later** (asked again at the next start) or **Skip this version**. Without internet access, or
with updates switched off, the program starts as fast as ever – the check never blocks starting or closing.

How an update is checked:

1. `https://advanced-ctrl-f.giit.ch/updates/latest.json` describes the newest version (version, archive
   address, size, SHA-256). It is signed with the maintainer's Ed25519 key; the program contains only the
   public key and rejects any description without a valid signature – so even someone with access to the
   web server cannot publish an update.
2. Only a higher version is accepted, and only an archive below `updates/` on that site. The newest version
   ever offered is remembered: if the server later offers an older one than that or than the installed
   version (e.g. an old, genuinely signed description played back by an attacker), the check reports an
   error instead of "up to date". (The description has no expiry date: someone controlling the server can
   still keep showing the newest description you already know, i.e. hold back a newer release.)
3. Size and SHA-256 of the downloaded archive must match the signed values, and the archive must contain
   exactly that version of the program. Archive and signed description wait in `data/updates/staged-<version>/`.
4. When updating, signature, checksum and version (higher than the installed one) are checked again and the
   archive is unpacked afresh – nothing in `data/updates/` is trusted just because it is there. The program
   files are moved to `data/updates/backup-<version>/` and replaced; `data/`, `config/` and `python/` are
   never touched. If anything fails, the backup is restored; if the computer is switched off in the middle,
   the launcher rolls the update back at the next start. The launcher then installs changed packages.

A program folder that is a Git checkout is never changed (update it with `git pull`).

Manual downloads: `https://advanced-ctrl-f.giit.ch/updates/SHA256SUMS` lists the SHA-256 of every release
archive and is signed with the same key (`SHA256SUMS.sig`). `python3 tools/verify_download.py
AdvancedCtrlF-<version>.zip` (run from a copy you already trust, e.g. a Git checkout) checks the signature
and the archive.

## Folder layout

```
start.cmd / start.sh   launchers (Windows / Linux and macOS)
start.command          macOS double-click launcher (runs start.sh)
advanced-ctrl-f(.cmd)  command line (macOS and Linux / Windows)
advanced_ctrl_f.py     entry point of the window
advanced_ctrl_f_cli.py entry point of the command line
app/                   application code (extractors, search, UI, cli = command line, folders = its indexes)
skill/                 optional skill for AI agents
tools/                 helper scripts used by the launchers
tests/                 automated tests
config/config.json     settings                          (created on first start)
data/documents/        copies of the added documents     (originals are never modified)
data/index/            one JSON per document: text passages with their location
data/folders/          indexes of the command line, one file per folder
data/tessdata/         OCR language packs (managed via Menu → Languages and packs)
data/models/meaning/   model for search by meaning (optional, managed there as well)
data/updates/          prepared update and the backup of the previous version
python/                local Python
```

The JSON files in `data/index/` are plain and documented by example – each passage looks like
`{"loc": {"kind": "page", "page": 3, "line": 12}, "text": "..."}`.

## Security

- Python runs in isolated mode (`-I`): no `PYTHONPATH`, no user site-packages, no current directory on `sys.path`
- Downloads only over HTTPS, and checked as follows:
  - Python: SHA-256 against the published checksums; on Windows SHA-512 plus the code signature of the
    Python Software Foundation. A Python installer placed in `python\` by hand is run only with a valid
    signature of the Python Software Foundation.
  - OCR language packs: pinned to a fixed commit of `tesseract-ocr/tessdata_fast`; each pack must match its
    SHA-256 in `app/ocr_checksums.py`. Packs copied from a local Tesseract installation are used as they are.
  - Meaning model: pinned to a fixed revision; each file must match its SHA-256 in `app/semantic.py`.
  - Updates: valid Ed25519 signature and matching SHA-256 (see *Updates*).
  - Python packages: exact versions, installed by pip with `--require-hashes` – every downloaded wheel must
    match a SHA-256 recorded in `requirements.txt` (dependencies of dependencies included), so PyPI cannot
    deliver a different file or a newer version unnoticed. New package versions only arrive with a program
    update, after the tests ran with them. The background Python updates stay within `# python-max`.
  - pip itself (only for a Python that comes without it): official wheel from PyPI, SHA-256-verified.
  - Documents added from a link are user content and are not checked – they are only read, never run.
- Office files that can contain macros (.docm, .xlsm, .pptm, .doc, .xls, .ppt, …) and OpenDocument files
  that contain macros or scripts are never opened from the program – only their folder is shown
- On Windows the copies in `data/documents/` keep the "downloaded from the internet" mark (Mark of the Web) of
  the original, of the archive they came from, or of the link they were downloaded from – Office and PDF
  readers then use protected view
- XML with entity definitions is rejected in every encoding (no XXE / "billion laughs"); archives are
  extracted without path traversal or links, and with one size limit for an archive and everything nested in
  it; parts of Office files, OpenDocument files and EPUBs are unpacked in blocks with a size limit (for Excel
  files the real size of every part is measured before openpyxl reads them). ZIP entries compressed with
  bzip2 or LZMA are skipped – Python decompresses those without an output limit
- Links to a GitHub sub folder cannot reach outside the downloaded repository (`..` is refused)
- Documents are copied without execute permission; executable file types are never launched
- On macOS and Linux, `data/` and `config/` are readable by your user only, and so are the copies of documents
- External programs are started with argument lists, never through a shell; Windows tools (PowerShell, cmd,
  explorer, chcp, tar, …) are called with their full system path, never looked up in the current folder.
  `start.cmd` treats folder and file names as text, so a folder name like `a & calc` cannot run anything
- The Windows download fallback (PowerShell) gives your Windows sign-in only to the company proxy, never to
  the server of a link, and stops at the size limit
- Addresses of downloaded links are logged without query string (no access tokens of pre-signed links in
  `data/advanced_ctrl_f.log` or in copied diagnostics)
- Command line: every folder has an index file of its own and a search opens exactly one, so its hits come from that
  folder alone. Links and Windows junctions that lead out of the folder are left out; `show` reads indexed documents
  from the index and no other file. Query text is always quoted, never database syntax. Control characters and
  invisible direction marks from documents and file names are taken out of the text output and escaped in JSON
- The copies in `data/documents/` and the indexes in `data/index/` and `data/folders/` are stored unencrypted – protect the program
  folder like the originals (e.g. on an encrypted drive). Deleting the program folder removes them.

What remains: like every document search, the program parses untrusted files with libraries (PyMuPDF for
PDF and images, Qt, openpyxl, xlrd, Python's XML and ZIP modules). A crafted file could hit an unknown bug in
one of them; updates keep these libraries current. Program updates are trusted because they are signed with
the developer's key – if you prefer to update deliberately, switch off *Menu → Automatic updates* and use
*Check for updates now* when you want; each archive can also be checked by hand against `SHA256SUMS`.

## Tests

```
python/python/bin/python3 -I tests/test_all.py      # Linux
python\python\python.exe -I tests\test_all.py        # Windows
python/python/bin/python3 -I tests/test_cli.py       # command line and folder indexes
python/python/bin/python3 -I tests/smoke_gui.py      # GUI smoke test (works without a screen)
```

Every push runs the real launchers and all tests on Linux, macOS and Windows (GitHub Actions,
`.github/workflows/test.yml`), including the Python download/verification and the OCR data download.

The tests generate small sample files for every format (partly with German text to cover umlauts and language
detection) and check extraction, locations and ranking.
