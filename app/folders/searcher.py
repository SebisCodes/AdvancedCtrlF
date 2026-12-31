"""Finds passages in the index of one folder and ranks them.

  1. The query language and the word forms are those of the window (app/search.py).
  2. SQLite collects candidates: passages with all query words first, then, if they are few,
     passages with some of them. Headings count more than text, file names less.
  3. The best candidates are ranked by the rules of the window: BM25 with the weight of each
     word form, share of the query words found (rare words count more), closeness and order of
     the words. Words that stand elsewhere in the same section count nearly as much.
"""
from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from ..search import (B, K1, WEIGHT_PREFIX, Query, Term, expand_term, format_location, get_snippet, get_word_window,
                      get_words_within, is_in_scope, norm, parse_query, target_of, token_spans, tokenize)

WEIGHT_NAME, WEIGHT_HEADING, WEIGHT_BODY = 0.4, 4.0, 1.0
MIN_CANDIDATES = 300      # passages ranked in detail
FREQUENT_SHARE = 0.1      # words in more passages than this share give way to rarer ones
MIN_FREQUENT = 1000       # ... from this number of passages on
SECTION_CANDIDATES = 100  # best passages whose section is searched for missing words
SECTION_REACH = 10        # passages before and after that are looked at
SECTION_SHARE = 0.8       # value of a word elsewhere in the section


class EmptyQuery(ValueError):
    """The query holds no word to look for."""


@dataclass
class FolderHit:
    """One passage found in a folder."""
    file: str                 # path inside the folder
    kind: str
    number: int               # position of the passage in the document, from 1
    loc: dict                 # location of the best match (page, line, slide, cell)
    headings: list[str]
    text: str
    snippet: str
    score: float
    nearby: list[str]         # query words that stand elsewhere in the same section
    missing: list[str]        # query words that are absent from the section
    relevance: int = 0        # 1..100 relative to the best hit

    @property
    def location(self) -> str:
        """str: location as text, such as "Line 12" or "p. 3, l. 4"."""
        return format_location(self.loc)


@dataclass
class FolderResult:
    """Answer to a query."""
    hits: list[FolderHit] = field(default_factory=list)
    more: bool = False                                      # further passages match
    similar: dict[str, list[str]] = field(default_factory=dict)   # unknown query word -> words used in its place


class DiskWords:
    """Vocabulary of an index, for expand_term."""

    def __init__(self, con: sqlite3.Connection) -> None:
        """Use the word list of an index.

        Args:
            con (sqlite3.Connection): the index.
        """
        self.con = con
        self._counts: dict[str, int] = {}

    def _read(self, sql: str, args: tuple) -> list[str]:
        """Read words and remember their numbers of passages.

        Args:
            sql (str): query for the columns word and passages.
            args (tuple): its values.
        Returns:
            list[str]: the words.
        """
        rows = self.con.execute(sql, args).fetchall()
        self._counts.update(rows)
        return [word for word, _ in rows]

    def df(self, word: str) -> int:
        """Number of passages with a word.

        Args:
            word (str): index word.
        Returns:
            int: the number, 0 for an unknown word.
        """
        if word not in self._counts:
            row = self.con.execute("SELECT passages FROM words WHERE word = ?", (word,)).fetchone()
            self._counts[word] = row[0] if row else 0
        return self._counts[word]

    def find_prefixed(self, prefix: str, limit: int = 2000) -> list[str]:
        """Words that start with a prefix.

        Args:
            prefix (str): folded beginning of the words.
            limit (int): largest number of words returned.
        Returns:
            list[str]: the words in alphabetical order.
        """
        return self._read("SELECT word, passages FROM words WHERE word >= ? AND word < ? ORDER BY word LIMIT ?",
                          (prefix, prefix + "\U0010ffff", limit))

    def find_containing(self, part: str, limit: int = 3000) -> list[str]:
        """Words that contain a part behind their first letter.

        Args:
            part (str): folded part of a word.
            limit (int): largest number of words returned.
        Returns:
            list[str]: the words, the most frequent first.
        """
        return self._read("SELECT word, passages FROM words WHERE instr(word, ?) > 1 ORDER BY passages DESC LIMIT ?",
                          (part, limit))

    def find_similar(self, word: str, distance: int) -> list[tuple[int, str]]:
        """Words within an edit distance of a word.

        A word with n edits keeps at least one of n + 1 pieces unchanged; SQLite looks for the pieces.

        Args:
            word (str): folded word.
            distance (int): largest number of edits.
        Returns:
            list[tuple[int, str]]: (number of edits, word).
        """
        cuts = [len(word) * i // (distance + 1) for i in range(distance + 2)]
        pieces = [word[a:b] for a, b in zip(cuts, cuts[1:])]
        found = self._read("SELECT word, passages FROM words WHERE length(word) BETWEEN ? AND ? AND ("
                           + " OR ".join(["instr(word, ?)"] * len(pieces)) + ")",
                           (len(word) - distance, len(word) + distance, *pieces))
        return get_words_within(word, found, distance)


def format_words(words) -> str:
    """Full-text expression for any of several words or phrases.

    Args:
        words (Iterable[str]): index words, or phrases with spaces between their words.
    Returns:
        str: the quoted words joined with OR.
    """
    return "(" + " OR ".join('"' + w.replace('"', '""') + '"' for w in words) + ")"


def format_term(term: Term, words: dict[str, float]) -> str:
    """Full-text expression for everything a query word stands for.

    Args:
        term (Term): the query word.
        words (dict[str, float]): its index words, see expand_term.
    Returns:
        str: the index words joined with OR; an explicit prefix* stands as one prefix search.
    """
    if not term.prefix:
        return format_words(words)
    others = [w for w in words if not w.startswith(term.base)]
    prefix = f'{format_words([term.base])[1:-1]} *'
    return f"({prefix} OR {format_words(others)})" if others else f"({prefix})"


def get_phrases(terms: list[Term], langs: list[str]) -> list[str]:
    """Index forms of a phrase, one per language of the index.

    Args:
        terms (list[Term]): words of the phrase.
        langs (list[str]): languages of the documents.
    Returns:
        list[str]: index words joined with spaces.
    """
    return list(dict.fromkeys(" ".join(norm(t.word, lang) for t in terms) for lang in (None, *langs)))


def build_filter(query: Query, langs: list[str]) -> tuple[str, str]:
    """Full-text expressions for the required phrases and the excluded words.

    Args:
        query (Query): the query.
        langs (list[str]): languages of the documents.
    Returns:
        tuple[str, str]: text before and after the expression for the query words.
    """
    before = "".join(f"({{heading body}} : {format_words(get_phrases(p, langs))}) AND " for p in query.phrases)
    after = "".join(f" NOT ({{heading body}} : {format_words(x[0].forms if len(x) == 1 else get_phrases(x, langs))})"
                    for x in query.exclude)
    return before, after


def find_candidates(con: sqlite3.Connection, expression: str, limit: int, scoped: bool) -> list[int]:
    """Best passages for a full-text expression.

    Args:
        con (sqlite3.Connection): the index.
        expression (str): FTS5 expression.
        limit (int): largest number of passages.
        scoped (bool): True looks only at the documents of the table scope.
    Returns:
        list[int]: passage ids, best first.
    """
    scope = "AND rowid IN (SELECT id FROM passages WHERE file_id IN (SELECT id FROM scope))" if scoped else ""
    return [row[0] for row in con.execute(
        f"SELECT rowid FROM terms WHERE terms MATCH ? {scope} "
        f"ORDER BY bm25(terms, {WEIGHT_NAME}, {WEIGHT_HEADING}, {WEIGHT_BODY}) LIMIT ?", (expression, limit))]


def set_scope(con: sqlite3.Connection, query: Query) -> bool:
    """Write the documents that pass type:, file: and folder: into the temporary table scope.

    Args:
        con (sqlite3.Connection): the index.
        query (Query): the query.
    Returns:
        bool: True when the query has such a filter.
    """
    if not (query.kinds or query.files or query.folders):
        return False
    con.execute("CREATE TEMP TABLE IF NOT EXISTS scope(id INTEGER PRIMARY KEY)")
    con.execute("DELETE FROM scope")
    con.executemany("INSERT INTO scope VALUES (?)",
                    [(i,) for i, path, kind in con.execute("SELECT id, path, kind FROM files").fetchall()
                     if is_in_scope({"display_name": path, "kind": kind}, query)])
    return True


@dataclass
class Passage:
    """A candidate with everything its rank depends on."""
    file_id: int
    file: str
    kind: str
    number: int
    loc: dict
    text: str
    lang: str | None
    spans: list[tuple[int, int, str]]                       # start, end and index word
    heading_words: set[str]
    name_words: set[str]


def read_passages(con: sqlite3.Connection, ids: list[int]) -> list[Passage]:
    """Load candidates.

    Args:
        con (sqlite3.Connection): the index.
        ids (list[int]): passage ids.
    Returns:
        list[Passage]: the passages with their index words.
    """
    out = []
    for i in ids:
        file_id, path, kind, lang, number, loc, text = con.execute(
            "SELECT f.id, f.path, f.kind, f.lang, p.number, p.loc, p.text FROM passages p JOIN files f ON f.id = p.file_id "
            "WHERE p.id = ?", (i,)).fetchone()
        loc, lang = json.loads(loc), None if lang == "und" else lang
        headings = get_headings(loc)
        out.append(Passage(file_id, path, kind, number, loc, text, lang, list(token_spans(text, lang)),
                           set(tokenize(headings[-1], lang)) if headings else set(),
                           {w for part in (path, *headings[:-1]) for w in tokenize(part, lang)}))
    return out


def get_headings(loc: dict) -> list[str]:
    """Headings above a passage.

    Args:
        loc (dict): location of the passage.
    Returns:
        list[str]: from the outermost to the nearest one; empty for a passage without heading.
    """
    return loc.get("headings") or ([loc["title"]] if loc.get("title") else [])


def get_rarity(words: DiskWords, expansion: dict[str, float], total: int) -> float:
    """Rarity of a query word (inverse document frequency) by its most frequent exact form.

    Compounds and similar words take over this value, so that a rare compound counts less than
    the word itself.

    Args:
        words (DiskWords): vocabulary of the index.
        expansion (dict[str, float]): index words and weights of the query word.
        total (int): number of passages.
    Returns:
        float: the rarity; a word the index lacks has the highest one.
    """
    exact = [w for w, weight in expansion.items() if weight >= 0.95] or list(expansion)
    count = max(map(words.df, exact), default=0)
    return math.log(1 + (total - count + 0.5) / (count + 0.5))


def get_score(passage: Passage, expansions: list[dict[str, float]], rarities: list[float],
              average: float, phrase: bool) -> tuple[float, list[int]]:
    """Rank value of a passage, before the share of the query words found counts.

    Args:
        passage (Passage): the candidate.
        expansions (list[dict[str, float]]): index words and weights per query word.
        rarities (list[float]): rarity per query word, see get_rarity.
        average (float): mean number of words of the candidates.
        phrase (bool): True for a query with a phrase.
    Returns:
        tuple[float, list[int]]: the value, and the positions of the query words found.
    """
    places: dict[str, list[int]] = defaultdict(list)
    for position, (_, _, word) in enumerate(passage.spans):
        places[word].append(position)
    length = K1 * (1 - B + B * len(passage.spans) / average)
    total, found, positions = 0.0, [], []
    for number, words in enumerate(expansions):
        body = heading = name = 0.0
        where: list[int] = []
        for word, weight in words.items():
            value = weight * rarities[number]
            if word in places:
                tf = len(places[word])
                score = value * tf * (K1 + 1) / (tf + length)
                if score > body:
                    body, where = score, places[word]
            if word in passage.heading_words:
                heading = max(heading, value)
            if word in passage.name_words:
                name = max(name, value)
        if body or heading or name:
            found.append(number)
            total += WEIGHT_BODY * body + WEIGHT_HEADING * heading + WEIGHT_NAME * name
        if where:
            positions.append(where)
    if len(positions) > 1:
        window, ordered = get_word_window(positions)
        total *= 1 + 0.8 * (len(positions) - 1) / max(1, window - len(positions) + 1)
        total *= 1.4 if ordered else 1.0
    return total * (1.3 if phrase else 1.0), found


def get_share(found: list[int], nearby: list[int], rarities: list[float]) -> float:
    """Factor for the share of the query words a passage and its section hold.

    Args:
        found (list[int]): positions of the query words in the passage.
        nearby (list[int]): positions of further query words in its section.
        rarities (list[float]): rarity per query word.
    Returns:
        float: 0.1 to 1.
    """
    value = sum(rarities[i] for i in found) + SECTION_SHARE * sum(rarities[i] for i in nearby)
    return 0.1 + 0.9 * (value / sum(rarities)) ** 3


def find_nearby(con: sqlite3.Connection, passage: Passage, expansions: list[dict[str, float]],
                absent: list[int]) -> list[int]:
    """Look for missing query words in the other passages of the same section.

    Args:
        con (sqlite3.Connection): the index.
        passage (Passage): the candidate.
        expansions (list[dict[str, float]]): index words per query word.
        absent (list[int]): positions of the query words the passage lacks.
    Returns:
        list[int]: positions of the query words found there.
    """
    headings = get_headings(passage.loc)
    if not headings or not absent:
        return []
    rows = {n: (loc, text) for n, loc, text in con.execute(
        "SELECT number, loc, text FROM passages WHERE file_id = ? AND number BETWEEN ? AND ?",
        (passage.file_id, passage.number - SECTION_REACH, passage.number + SECTION_REACH))}
    words: set[str] = set()
    for step in (-1, 1):
        number = passage.number + step
        while number in rows and get_headings(json.loads(rows[number][0])) == headings:
            words.update(tokenize(rows[number][1], passage.lang))
            number += step
    return [i for i in absent if words & expansions[i].keys()]


def rank_passages(con: sqlite3.Connection, passages: list[Passage], expansions: list[dict[str, float]],
                  rarities: list[float], phrase: bool) -> list[tuple[float, Passage, list[int], list[int]]]:
    """Order candidates by their rank value.

    Args:
        con (sqlite3.Connection): the index.
        passages (list[Passage]): the candidates.
        expansions (list[dict[str, float]]): index words and weights per query word.
        rarities (list[float]): rarity per query word.
        phrase (bool): True for a query with a phrase.
    Returns:
        list[tuple[float, Passage, list[int], list[int]]]: value, passage, and positions of the
            query words in the passage and elsewhere in its section; best first.
    """
    def get_order(entry: tuple) -> tuple:
        score = entry[0] + SECTION_SHARE * sum(rarities[i] for i in entry[3])
        return -score * get_share(entry[2], entry[3], rarities), entry[1].file, entry[1].number

    average = max(1.0, sum(len(p.spans) for p in passages) / max(1, len(passages)))
    ranked = [(score, p, found, []) for p in passages
              for score, found in [get_score(p, expansions, rarities, average, phrase)]]
    ranked.sort(key=get_order)
    for i, (score, passage, found, _) in enumerate(ranked[:SECTION_CANDIDATES]):
        absent = [n for n in range(len(expansions)) if n not in found]
        ranked[i] = (score, passage, found, find_nearby(con, passage, expansions, absent))
    ranked.sort(key=get_order)
    return [(-get_order(entry)[0], *entry[1:]) for entry in ranked]


def expand_query(words: DiskWords, query: Query) -> tuple[list[dict[str, float]], dict[str, list[str]]]:
    """Index words of every query word.

    Args:
        words (DiskWords): vocabulary of the index.
        query (Query): the query.
    Returns:
        tuple[list[dict[str, float]], dict[str, list[str]]]: index words and weights per query
            word, and for query words the index lacks the words used in their place.
    """
    open_end = not query.raw.endswith((" ", '"'))
    expansions, similar = [], {}
    for i, term in enumerate(query.terms):
        found = expand_term(words, term, open_end and i == len(query.terms) - 1)
        if term.prefix:                                     # every word with the prefix, however many there are
            found = {**dict.fromkeys(words.find_prefixed(term.base, 100_000), WEIGHT_PREFIX), **found}
        if found and max(found.values()) < 0.6:
            similar[term.word] = list(found)[:5]
        expansions.append(found)
    return expansions, similar


def search_index(con: sqlite3.Connection, text: str, limit: int, one_per_file: bool = False) -> FolderResult:
    """Search the index of one folder.

    Args:
        con (sqlite3.Connection): the index.
        text (str): query in the language of the window.
        limit (int): largest number of hits.
        one_per_file (bool): True keeps the best hit of every document.
    Returns:
        FolderResult: ranked hits.
    """
    langs = [lang for lang, in con.execute("SELECT DISTINCT lang FROM files WHERE lang <> 'und'")]
    query = parse_query(text, langs)
    if query.empty:
        raise EmptyQuery("the query holds no word to look for")
    words = DiskWords(con)
    expansions, similar = expand_query(words, query)
    scoped = set_scope(con, query)
    before, after = build_filter(query, langs)
    room = max(MIN_CANDIDATES, limit * (10 if one_per_file else 3))
    ids: list[int] = []
    parts = [format_term(t, e) for t, e in zip(query.terms, expansions)]
    if all(expansions):
        ids = find_candidates(con, f"({before}{' AND '.join(parts)}){after}", room, scoped)
    total = con.execute("SELECT count(*) FROM passages").fetchone()[0]
    if len(ids) < max(limit, 1) and any(expansions) and len(expansions) > 1:
        ceiling = max(MIN_FREQUENT, FREQUENT_SHARE * total)
        known = [i for i, e in enumerate(expansions) if e]
        rare = [i for i in known if max(map(words.df, expansions[i])) <= ceiling]
        more = find_candidates(con, f"({before}({' OR '.join(parts[i] for i in rare or known)})){after}", room, scoped)
        ids = list(dict.fromkeys(ids + more))
    passages = read_passages(con, ids)
    rarities = [get_rarity(words, e, total) for e in expansions]
    ranked = rank_passages(con, passages, expansions, rarities, bool(query.phrases))
    if one_per_file:
        best: dict[str, tuple] = {}
        for entry in ranked:
            best.setdefault(entry[1].file, entry)
        ranked = list(best.values())
    marked = {w for e in expansions for w in e}
    result = FolderResult(more=len(ranked) > limit or len(ids) >= room, similar=similar)
    result.hits = [build_hit(*entry, query, marked) for entry in ranked[:limit]]
    for hit in result.hits:
        hit.relevance = max(1, round(100 * hit.score / (result.hits[0].score or 1.0)))
    return result


def build_hit(score: float, passage: Passage, found: list[int], nearby: list[int], query: Query,
              marked: set[str]) -> FolderHit:
    """Turn a ranked passage into a hit with location and snippet.

    Args:
        score (float): rank value.
        passage (Passage): the passage.
        found (list[int]): positions of the query words in the passage.
        nearby (list[int]): positions of the query words elsewhere in its section.
        query (Query): the query.
        marked (set[str]): index words that count as matches.
    Returns:
        FolderHit: the hit.
    """
    spans = [(start, end) for start, end, word in passage.spans if word in marked]
    snippet, _, offset = get_snippet(passage.text, spans)
    return FolderHit(passage.file, passage.kind, passage.number, target_of(passage.loc, passage.text, offset),
                     get_headings(passage.loc), passage.text, snippet, score,
                     [query.terms[i].word for i in nearby],
                     [t.word for i, t in enumerate(query.terms) if i not in found and i not in nearby])
