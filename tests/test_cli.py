"""Tests for the command line and the folder indexes. Security cases stand first.

Run:  python -I tests/test_cli.py [TestClass ...]
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import cli  # noqa: E402
from app.extractors.textual import split_markdown  # noqa: E402
from app.folders import indexer, searcher, storage  # noqa: E402

LAW = """# Bürgerliches Gesetzbuch (BGB)

## Buch 2

### § 822 Herausgabepflicht Dritter

Wendet der Empfänger das Erlangte einem Dritten zu, so haftet dieser nach § 823.

### § 823 Schadensersatzpflicht

(1) Wer vorsätzlich das Leben oder den Körper verletzt, ist zum Ersatz verpflichtet.

(2) Die gleiche Verpflichtung trifft den Störer.

### § 573c Fristen der ordentlichen Kündigung

Die Kündigungsfrist im Mietvertrag beträgt drei Monate.

### § 626 Fristlose Kündigung aus wichtigem Grund

Eine fristlose Kündigung ist möglich. Die Kündigung ist im Dienstvertrag fristlos.
"""


class Base(unittest.TestCase):
    def setUp(self):
        """Create an empty working folder with a data folder of its own."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {storage.DATA_VARIABLE: str(self.tmp / "indexes")})
        env.start()
        self.addCleanup(env.stop)
        self.laws = self.write_files("laws", {"bgb.md": LAW, "sub/miete.txt": "Die Miete nach § 823 ist fällig."})

    def write_files(self, folder, files):
        """Write text files.

        Args:
            folder (str): folder below the working folder.
            files (dict[str, str]): path -> text.
        Returns:
            Path: the folder.
        """
        for name, text in files.items():
            path = self.tmp / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")
        return self.tmp / folder

    def run_cli(self, *args):
        """Run the command line in this process.

        Args:
            *args (object): the arguments.
        Returns:
            tuple[int, str, str]: exit code, stdout and stderr.
        """
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main([str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def index(self, folder, *args):
        """Index a folder and check that it worked.

        Args:
            folder (Path): the folder.
            *args (str): further arguments.
        Returns:
            dict: the summary.
        """
        code, out, err = self.run_cli("index", folder, "--json", *args)
        self.assertEqual(code, cli.EXIT_OK, err)
        return json.loads(out)

    def find(self, folder, query, *args):
        """Search a folder and return the hits.

        Args:
            folder (Path): the folder.
            query (str): the query.
            *args (str): further arguments.
        Returns:
            list[dict]: the hits.
        """
        code, out, err = self.run_cli("search", folder, query, "--json", *args)
        self.assertIn(code, (cli.EXIT_OK, cli.EXIT_NOTHING), err)
        hits = json.loads(out)["hits"]
        self.assertEqual(code, cli.EXIT_OK if hits else cli.EXIT_NOTHING)
        return hits


class FolderLimitTests(Base):
    def test_hits_come_from_the_named_folder_alone(self):
        swiss = self.write_files("laws-swiss", {"or.md": "## Art. 41 Haftung\n\nSchadensersatz und Geheimwort."})
        self.index(self.laws)
        self.index(swiss)
        self.assertEqual({h["name"] for h in self.find(self.laws, "Schadensersatz")}, {"bgb.md"})
        self.assertEqual({h["name"] for h in self.find(swiss, "Schadensersatz")}, {"or.md"})
        self.assertEqual(self.find(self.laws, "Geheimwort"), [])
        for hit in self.find(self.laws, "Kündigung"):
            self.assertTrue(Path(hit["path"]).is_relative_to(self.laws), hit["path"])

    def test_unknown_folder_is_an_error_of_its_own(self):
        self.index(self.laws)
        for folder in ("", "  ", self.tmp, self.laws / "sub", self.tmp / "law", str(self.laws) + "x", self.laws / "..",
                       self.laws / "bgb.md"):
            for command in (("search", folder, "Kündigung"), ("show", folder, "bgb.md", "--line", "1"), ("remove", folder)):
                code, out, err = self.run_cli(*command)
                self.assertEqual((code, out), (cli.EXIT_UNKNOWN, ""), command)
                self.assertTrue(err)
        self.assertEqual(self.run_cli("search", "Kündigung")[0], cli.EXIT_USAGE)       # folder left out
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.laws)                                                            # an indexed folder
        self.assertEqual(self.run_cli("search", "", "Kündigung")[0], cli.EXIT_UNKNOWN)
        self.assertTrue(self.find(".", "Kündigung"))
        self.assertTrue(self.find(self.laws / "sub" / "..", "Kündigung"))              # the same folder, written differently

    def test_links_leading_outside_are_left_out(self):
        secret = self.write_files("secret", {"key.md": "Geheimwort im Tresor"})
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(secret), str(self.laws / "junction"))
        else:
            (self.laws / "file.md").symlink_to(secret / "key.md")
            (self.laws / "folder").symlink_to(secret, target_is_directory=True)
        self.assertEqual(self.index(self.laws)["documents"], 2)
        self.assertEqual(self.find(self.laws, "Geheimwort"), [])
        self.assertEqual(self.find(self.laws, "Tresor"), [])

    @unittest.skipIf(os.name == "nt" or not shutil.which("git"), "needs Git and symbolic links")
    def test_repository_with_links_leading_outside(self):
        secret = self.write_files("secret", {"key.md": "Geheimwort im Tresor"})
        (self.laws / "file.md").symlink_to(secret / "key.md")
        (self.laws / "folder").symlink_to(secret, target_is_directory=True)
        for command in (("init", "-q"), ("add", "-A")):
            subprocess.run(["git", "-C", str(self.laws), *command], check=True, capture_output=True)
        self.assertEqual(self.index(self.laws)["documents"], 2)
        self.assertEqual(self.find(self.laws, "Geheimwort"), [])

    def test_show_reads_indexed_documents_alone(self):
        secret = self.write_files("secret", {"key.md": "Geheimwort"})
        self.index(self.laws)
        self.write_files("laws", {"later.md": "Geheimwort"})
        for document in ("../secret/key.md", secret / "key.md", "sub/../../secret/key.md", "later.md", "", ".", "/etc/passwd"):
            code, out, _ = self.run_cli("show", self.laws, document, "--line", "1")
            self.assertEqual((code, out), (cli.EXIT_MISSING, ""), document)
        self.assertEqual(self.run_cli("show", self.laws, self.laws / "bgb.md", "--line", "1")[0], cli.EXIT_OK)

    @unittest.skipIf(os.name == "nt", "permissions of macOS and Linux")
    def test_indexes_are_private(self):
        self.index(self.laws)
        self.assertEqual((self.tmp / "indexes").stat().st_mode & 0o077, 0)


class HostileContentTests(Base):
    EVIL = "Kündigung \x1b[2J\x1b]0;title\x07 \u202egnp.exe \x9b31m \x00 Ende"

    def test_control_characters_stay_out_of_the_output(self):
        self.write_files("laws", {"evil.md": f"# Titel \x1b[31m\u202e\n\n{self.EVIL}\n"})
        if os.name != "nt":
            self.write_files("laws", {"na\x1b[2Jme\nzeile.md": "Kündigung im Namen"})
        self.index(self.laws)
        outputs = [self.run_cli("search", self.laws, "Kündigung"), self.run_cli("search", self.laws, "Kündigung", "--json"),
                   self.run_cli("show", self.laws, "evil.md", "--line", "3"),
                   self.run_cli("show", self.laws, "evil.md", "--line", "3", "--json"),
                   self.run_cli("search", self.laws, "\x1b[2Jxyz")]
        for _, out, err in outputs:
            for char in "\x1b\x07\x9b\x00\u202e":
                self.assertNotIn(char, out + err)
        self.assertIn("Ende", outputs[2][1])
        passage = [h for h in json.loads(outputs[1][1])["hits"] if h["name"] == "evil.md"][0]["passage"]
        self.assertIn("\x1b[2J", passage)                                              # JSON keeps the text, escaped

    def test_database_syntax_in_queries_is_plain_text(self):
        self.index(self.laws)
        before = self.find(self.laws, "Kündigung")
        for query in ('Kündigung" OR "', "Kündigung OR NEAR(a b)", "body:Kündigung", "Kündigung) AND (", "{heading} : Kündigung",
                      "Kündigung'; DROP TABLE files; --", "Kündigung ^ + - *", '"Kündigung', "Kündigung AND NOT", "Kündigung\\"):
            self.assertTrue(self.find(self.laws, query), query)
        self.assertEqual(self.find(self.laws, "Kündigung"), before)

    def test_broken_and_hostile_files_leave_the_rest_searchable(self):
        bomb = '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "Geheimwort">]><a>&x;</a>'
        self.write_files("laws", {"broken.docx": "PK broken", "broken.pdf": "%PDF-1.7 broken", "bomb.xml": bomb,
                                  "deep.json": "[" * 100_000, "marks.md": "#" * 50_000 + "\n" + "# " * 50_000 + "\n```\n" * 9999})
        summary = self.index(self.laws)
        self.assertEqual(summary["documents"], 7)
        self.assertLessEqual({"broken.docx", "bomb.xml"}, {p["relative_path"] for p in summary["problems"]})
        self.assertEqual(self.find(self.laws, "Geheimwort"), [])
        self.assertEqual(self.find(self.laws, "Dienstvertrag")[0]["name"], "bgb.md")
        self.assertEqual(self.find(self.laws, "broken file:docx")[0]["name"], "broken.docx")   # found by its name

    def test_archive_contents_stay_packed(self):
        import zipfile
        with zipfile.ZipFile(self.laws / "a.zip", "w") as z:
            z.writestr("../../evil.md", "Geheimwort")
        self.index(self.laws)
        self.assertEqual(self.find(self.laws, "Geheimwort"), [])
        self.assertFalse((self.tmp / "evil.md").exists())

    @unittest.skipUnless(sys.platform == "linux", "file names of any bytes")
    def test_file_name_with_invalid_unicode(self):
        with open(os.path.join(os.fsencode(self.laws), b"bad\xff.md"), "w") as f:
            f.write("Geheimwort")
        summary = self.index(self.laws)
        self.assertEqual((summary["documents"], summary["unnamed"]), (2, 1))


class UpdateTests(Base):
    def test_only_changed_files_are_read(self):
        self.write_files("laws", {"gone.md": "Verschwundenes Wort", "same.md": "Bleibt gleich"})
        self.index(self.laws)
        (self.laws / "gone.md").unlink()
        self.write_files("laws", {"bgb.md": LAW.replace("Dienstvertrag", "Arbeitsvertrag"), "new.md": "Neuland"})
        os.utime(self.laws / "same.md", ns=(1, 1))                                     # another time, the same content
        read, original = [], indexer.read_file
        with mock.patch.object(indexer, "read_file", lambda name, *a: read.append(name) or original(name, *a)):
            summary = self.index(self.laws)
        self.assertEqual(sorted(read), ["bgb.md", "new.md"])
        self.assertEqual([summary[k] for k in ("added", "changed", "removed", "unchanged", "documents")], [1, 1, 1, 2, 4])
        for query, names in (("Verschwundenes", []), ("Dienstvertrag", []), ("Arbeitsvertrag", ["bgb.md"]), ("Neuland", ["new.md"]),
                             ("Bleibt", ["same.md"])):
            self.assertEqual([h["name"] for h in self.find(self.laws, query)], names, query)

    def test_update_with_the_table_layout_of_older_sqlite(self):
        with mock.patch.object(storage.sqlite3, "sqlite_version_info", (3, 37, 0)):
            self.index(self.laws)
            self.write_files("laws", {"bgb.md": LAW.replace("Dienstvertrag", "Arbeitsvertrag")})
            self.assertEqual(self.index(self.laws)["changed"], 1)
            self.assertEqual(self.find(self.laws, "Dienstvertrag"), [])
            self.assertEqual(self.find(self.laws, "Arbeitsvertrag")[0]["name"], "bgb.md")

    def test_interrupted_update_goes_on(self):
        original = indexer.read_file

        def stop(name, *args):
            if name != "bgb.md":
                raise KeyboardInterrupt
            return original(name, *args)

        with mock.patch.object(indexer, "read_file", stop), mock.patch.object(indexer, "COMMIT_SECONDS", -1):
            self.assertEqual(self.run_cli("index", self.laws)[0], cli.EXIT_INTERRUPTED)
        code, out, err = self.run_cli("search", self.laws, "Kündigung", "--json")
        self.assertFalse(json.loads(out)["complete"])
        self.assertIn("incomplete", err)
        self.assertEqual(json.loads(self.run_cli("list", "--json")[1])["folders"][0]["state"], "incomplete")
        self.assertEqual(self.index(self.laws)["added"], 1)                            # the first file was kept
        self.assertEqual({h["name"] for h in self.find(self.laws, "823")}, {"bgb.md", "miete.txt"})

    def test_second_update_is_refused_while_searches_go_on(self):
        self.index(self.laws)
        with storage.open_lock(self.laws):
            self.assertEqual(self.run_cli("index", self.laws)[0], cli.EXIT_BUSY)
            self.assertEqual(self.run_cli("remove", self.laws)[0], cli.EXIT_BUSY)
            self.assertTrue(self.find(self.laws, "Kündigung"))
        self.index(self.laws)

    def test_search_keeps_its_view_while_an_update_commits(self):
        self.index(self.laws)
        find_candidates = searcher.find_candidates

        def find_then_update(*args):
            ids = find_candidates(*args)
            (self.laws / "bgb.md").unlink(missing_ok=True)
            self.index(self.laws)
            return ids

        with mock.patch.object(searcher, "find_candidates", find_then_update):
            self.assertEqual(self.find(self.laws, "Dienstvertrag")[0]["name"], "bgb.md")
        self.assertEqual(self.find(self.laws, "Dienstvertrag"), [])

    def test_damaged_index_is_reported_and_rebuilt(self):
        self.index(self.laws)
        storage.get_database_path(self.laws).write_bytes(b"no database" * 1000)
        opened, connect = [], storage.sqlite3.connect
        with mock.patch.object(storage.sqlite3, "connect", lambda *a, **k: opened.append(connect(*a, **k)) or opened[-1]):
            self.assertEqual(self.run_cli("search", self.laws, "Kündigung")[:2], (cli.EXIT_UNUSABLE, ""))
        for con in opened:
            with self.assertRaises(storage.sqlite3.ProgrammingError):                  # closed
                con.execute("SELECT 1")
        self.assertTrue(opened)
        self.assertTrue(self.index(self.laws)["rebuilt"])
        self.assertTrue(self.find(self.laws, "Kündigung"))

    def test_index_of_another_folder_is_refused(self):
        other = self.write_files("other", {"a.md": "Geheimwort"})
        self.index(self.laws)
        self.index(other)
        shutil.copyfile(storage.get_database_path(other), storage.get_database_path(self.laws))
        self.assertEqual(self.run_cli("search", self.laws, "Geheimwort")[:2], (cli.EXIT_UNUSABLE, ""))

    def test_missing_folder_keeps_its_index(self):
        self.index(self.laws)
        self.laws.rename(self.tmp / "moved")
        self.assertEqual(self.run_cli("index", self.laws)[0], cli.EXIT_MISSING)
        self.assertTrue(self.find(self.laws, "Kündigung"))
        self.assertEqual(json.loads(self.run_cli("list", "--json")[1])["folders"][0]["state"], "missing")

    def test_list_and_remove(self):
        self.index(self.laws)
        entry = json.loads(self.run_cli("list", "--json")[1])["folders"][0]
        self.assertEqual((entry["folder"], entry["state"], entry["documents"]), (str(self.laws), "current", 2))
        self.write_files("laws", {"new.md": "Neu"})
        entry = json.loads(self.run_cli("list", "--json")[1])["folders"][0]
        self.assertEqual((entry["state"], entry["added"]), ("changed", 1))
        self.assertEqual(self.run_cli("remove", self.laws)[0], cli.EXIT_OK)
        self.assertEqual(json.loads(self.run_cli("list", "--json")[1])["folders"], [])
        self.assertTrue((self.laws / "bgb.md").is_file())


class SearchTests(Base):
    def test_query_language(self):
        self.write_files("laws", {"en/lease.md": "The tenant may terminate the contracts early.", "note.txt": "Miete und Kaution"})
        self.index(self.laws)
        for query, first, heading in (
                ("§ 823", "bgb.md", "§ 823 Schadensersatzpflicht"), ("§ 573c BGB", "bgb.md", "§ 573c Fristen der ordentlichen Kündigung"),
                ("Kündigungsfrist Mietvertrag", "bgb.md", "§ 573c Fristen der ordentlichen Kündigung"),
                ('"fristlose Kündigung"', "bgb.md", "§ 626 Fristlose Kündigung aus wichtigem Grund"),
                ("KUENDIGUNGSFRIST", "bgb.md", "§ 573c Fristen der ordentlichen Kündigung"), ("Schadensersatzpflict", "bgb.md", "§ 823 Schadensersatzpflicht"),
                ("contract", "lease.md", ""), ("Miet* type:txt -Kaution", "miete.txt", ""), ("823 folder:sub", "miete.txt", ""),
                ("Miete file:note", "note.txt", "")):
            hits = self.find(self.laws, query)
            self.assertTrue(hits, query)
            self.assertEqual((hits[0]["name"], hits[0]["heading"], hits[0]["missing_words"]), (first, heading, []), query)
        for query in ('"Kündigung fristlose"', "Kaution type:md", "573d", "Kaution -Miete", "Kaution folder:sub"):
            self.assertEqual(self.find(self.laws, query), [], query)
        for query in ("§", "", "-Miete", "type:md"):
            self.assertEqual(self.run_cli("search", "--", self.laws, query)[0], cli.EXIT_USAGE, query)

    def test_partial_hits_name_the_missing_words(self):
        self.index(self.laws)
        hits = self.find(self.laws, "Störer Dienstvertrag")
        self.assertEqual({tuple(h["missing_words"]) for h in hits}, {("Störer",), ("Dienstvertrag",)})

    def test_words_spread_over_a_section_count_together(self):
        filler = "Allgemeiner Text ohne Belang. " * 30
        article = f"## Art. 336c Unzeit\n\nVerhinderung durch Krankheit.\n\n{filler}\n\nDie Sperrfrist endet.\n"
        self.write_files("laws", {"or.md": article + "\n## Art. 337 Anderes\n\nUrlaub\n",
                                  "short.md": "## Sperrfrist\n\nSperrfrist\n\n## Krankheit\n\nKrankheit\n"})
        self.index(self.laws)
        hits = self.find(self.laws, "Sperrfrist Krankheit")
        self.assertEqual((hits[0]["name"], hits[0]["missing_words"], len(hits[0]["section_words"])), ("or.md", [], 1))
        short = [h for h in hits if h["name"] == "short.md"]
        self.assertTrue(short and all(len(h["missing_words"]) == 1 for h in short))
        self.assertEqual({tuple(h["missing_words"]) for h in self.find(self.laws, "Urlaub Sperrfrist file:or")},
                         {("Urlaub",), ("Sperrfrist",)})                               # another section stays apart

    def test_limit_and_one_per_file(self):
        self.write_files("laws", {f"many/{i}.md": "## A\n\nKaution\n\n## B\n\nKaution" for i in range(8)})
        self.index(self.laws)
        code, out, _ = self.run_cli("search", self.laws, "Kaution", "--limit", "5", "--json")
        self.assertEqual((len(json.loads(out)["hits"]), json.loads(out)["more"]), (5, True))
        hits = self.find(self.laws, "Kaution", "--one-per-file")
        self.assertEqual((len(hits), len({h["path"] for h in hits})), (8, 8))
        with mock.patch.object(searcher, "MIN_CANDIDATES", 1):                         # one file fills the candidates
            self.write_files("laws", {"much.md": "## C\n\nPfand\n\n" * 30, "single.md": "Text und Pfand"})
            self.index(self.laws)
            result = json.loads(self.run_cli("search", self.laws, "Pfand", "--limit", "2", "--one-per-file", "--json")[1])
            self.assertTrue(len(result["hits"]) == 2 or result["more"])
        for limit in ("0", "-1", "x", "10001", "²"):
            self.assertEqual(self.run_cli("search", self.laws, "Kaution", "--limit", limit)[0], cli.EXIT_USAGE, limit)

    def test_line_numbers_point_into_the_file(self):
        text = ("---\r\ntitle: x\r\n---\r\n\r\n# Kopf ##\r\n\r\n```\r\n# Suchwort im Code\r\n```\r\n\r\n\r\n"
                + "Text ohne Treffer. " * 40 + "\r\n" + "Wort " * 700 + "Suchwort in langer Zeile\r\n\r\nSuchwort am Ende\r\n")
        self.write_files("laws", {"lines.md": text})
        self.index(self.laws)
        lines = text.split("\r\n")
        hits = self.find(self.laws, "Suchwort")
        self.assertEqual({h["line"] for h in hits}, {i for i, line in enumerate(lines, 1) if "Suchwort" in line})
        self.assertEqual({h["heading"] for h in hits}, {"Kopf"})
        code, out, _ = self.run_cli("show", self.laws, "lines.md", "--line", "13", "--context", "2", "--json")
        shown = json.loads(out)
        self.assertEqual((shown["first_line"], shown["text"].split("\n")), (11, [line.rstrip() for line in lines[10:15]]))

    def test_show_section(self):
        self.index(self.laws)
        shown = json.loads(self.run_cli("show", self.laws, "bgb.md", "--line", "13", "--section", "--json")[1])
        self.assertEqual(shown["heading"], "§ 823 Schadensersatzpflicht")
        self.assertIn("(1) Wer vorsätzlich", shown["text"])
        self.assertIn("(2) Die gleiche", shown["text"])
        self.assertNotIn("§ 573c", shown["text"])

    def test_places_without_lines(self):
        import samples
        folder = self.tmp / "office"
        samples.make_all(folder)
        for path in folder.iterdir():
            if path.name != "bericht.pptx":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.index(folder)
        hit = self.find(folder, "Umsatzentwicklung")[0]
        self.assertEqual((hit["line"], hit["location"]), (None, "Slide 1 · Image (alt text)"))
        code, out, _ = self.run_cli("show", folder, "bericht.pptx", "--passage", hit["passage_number"], "--context", "0", "--json")
        self.assertIn("Umsatzentwicklung", json.loads(out)["text"])
        self.assertEqual(self.run_cli("show", folder, "bericht.pptx", "--line", "1")[0], cli.EXIT_USAGE)
        self.assertEqual(self.run_cli("show", folder, "bericht.pptx", "--passage", "999")[0], cli.EXIT_MISSING)

    def test_markdown_passages_hold_every_line(self):
        chunks = split_markdown(LAW)
        lines = LAW.split("\n")
        seen = {c["loc"]["line"] + i: t for c in chunks for i, t in enumerate(c["text"].split("\n"))}
        self.assertEqual({n for n, line in enumerate(lines, 1) if line} - set(seen), set())
        self.assertTrue(all(lines[n - 1] == t for n, t in seen.items()))
        self.assertTrue(all(c["text"].count("### ") <= 1 for c in chunks))


class ProcessTests(Base):
    LAUNCHER = [str(ROOT / "advanced-ctrl-f.cmd")] if os.name == "nt" else ["/bin/bash", str(ROOT / "advanced-ctrl-f")]

    def run_launcher(self, *args, launcher=None, env=None):
        """Run the real launcher in a process of its own.

        Args:
            *args (object): arguments of the command line.
            launcher (list[str] | None): another way to call it.
            env (dict[str, str] | None): further environment variables.
        Returns:
            CompletedProcess[bytes]: the result.
        """
        return subprocess.run([*(launcher or self.LAUNCHER), *map(str, args)], capture_output=True, cwd=self.tmp, timeout=120,
                              env={**os.environ, "PYTHON_BIN": sys.executable, **(env or {})})

    def test_launcher_passes_arguments_output_and_exit_code(self):
        folder = self.write_files("a & b (x)", {"ü.md": LAW})
        result = self.run_launcher("index", folder)
        self.assertEqual(result.returncode, cli.EXIT_OK, result.stderr)
        result = self.run_launcher("search", folder, '"fristlose Kündigung"', "--json")
        self.assertEqual((result.returncode, result.stderr), (cli.EXIT_OK, b""))
        self.assertNotIn(b"\r\n", result.stdout)
        hits = json.loads(result.stdout.decode("utf-8"))["hits"]
        self.assertEqual((hits[0]["name"], hits[0]["heading"]), ("ü.md", "§ 626 Fristlose Kündigung aus wichtigem Grund"))
        self.assertEqual(self.run_launcher("search", folder, "Geheimwort").returncode, cli.EXIT_NOTHING)
        result = self.run_launcher("search", self.tmp, "Kündigung")
        self.assertEqual((result.returncode, result.stdout), (cli.EXIT_UNKNOWN, b""))

    @unittest.skipIf(os.name == "nt", "launcher of macOS and Linux")
    def test_launcher_through_a_link_ignores_planted_modules(self):
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / "acf").symlink_to(ROOT / "advanced-ctrl-f")
        planted = self.write_files("planted", {"json.py": "raise SystemExit(99)", "app/__init__.py": "raise SystemExit(99)"})
        result = subprocess.run(["/bin/bash", str(self.tmp / "bin" / "acf"), "list"], cwd=planted, capture_output=True, timeout=120,
                                env={**os.environ, "PYTHON_BIN": sys.executable, "PYTHONPATH": str(planted)})
        self.assertEqual(result.returncode, cli.EXIT_OK, result.stderr)

    def test_command_line_loads_its_own_modules_and_keeps_the_window_data(self):
        code = ("import sys, runpy; sys.modules['PySide6'] = None; sys.argv[0] = sys.argv.pop(1)\n"
                "try: runpy.run_path(sys.argv[0], run_name='__main__')\n"
                "finally: print(sorted(m for m in sys.modules if m.startswith(('app.ui', 'PySide6.'))), file=sys.stderr)")
        program = self.tmp / "program"
        shutil.copytree(ROOT / "app", program / "app", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "advanced_ctrl_f_cli.py", program)
        self.write_files("program", {"config/config.json": '{"cli_results": 1}', "data/index/0123456789abcdef.json": "{}",
                                     "data/documents/01234567_a.md": "Geheimwort"})
        before = {p: p.read_bytes() for d in ("config", "data") for p in (program / d).rglob("*") if p.is_file()}
        env = {k: v for k, v in os.environ.items() if k not in (storage.DATA_VARIABLE, "DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")}
        for args in (["index", self.laws], ["search", self.laws, "Kündigung", "--json"], ["list"]):
            result = subprocess.run([sys.executable, "-I", "-c", code, str(program / "advanced_ctrl_f_cli.py"), *map(str, args)],
                                    capture_output=True, env=env, timeout=120)
            self.assertEqual((result.returncode, result.stderr.strip()), (cli.EXIT_OK, b"[]"), args)
            if args[0] == "search":
                self.assertEqual(len(json.loads(result.stdout)["hits"]), 1)              # preset from config.json
        after = {p: p.read_bytes() for d in ("config", "data") for p in (program / d).rglob("*")
                 if p.is_file() and program / "data" / "folders" not in p.parents}
        self.assertEqual(after, before)
        self.assertTrue(any((program / "data" / "folders").glob("*.sqlite")))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    unittest.main(verbosity=2)
