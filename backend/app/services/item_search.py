"""Wardrobe search: a vocabulary-aware query parser, and the SQL it turns into.

No model is involved. A query is read word by word against the garment vocabulary
(backend/app/data/garment_vocabulary.json, its colour aliases and search synonyms, and the
translated labels copied into data/generated/search_labels.json), so "black linen shirt" becomes
three structured facets rather than three substrings. What the vocabulary does not know is free
text, which Postgres matches with full-text search (prefix matching) and pg_trgm similarity.

Semantics, shared by the wardrobe list and every bulk action through ItemService:
- terms of one facet are OR-ed ("black navy" = black or navy), facets are AND-ed;
- `-term`, `not term`, `without term` exclude; "quoted text" is matched literally;
- favourite, needs wash/dirty, never worn/unworn and worn recently are filters;
- a word one typo away from a vocabulary term is corrected ("jens" -> jeans), unless the same
  word appears in the person's own item names or brands, or is quoted.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import ColumnElement, Float, case, cast, false, func, literal, not_, or_, true
from sqlalchemy.sql.elements import literal_column

from app.models.item import ClothingItem
from app.utils.garment_vocabulary import (
    COLOR_ALIASES,
    COLORS,
    FITS,
    FORMALITY,
    MATERIALS,
    OCCASION_FORMALITY,
    OCCASIONS,
    PATTERNS,
    SEASONS,
    STYLES,
    SUBTYPES,
    TYPES,
)
from app.utils.search import contains_pattern

_DATA_DIR = Path(__file__).parent.parent / "data"
_VOCABULARY = json.loads((_DATA_DIR / "garment_vocabulary.json").read_text())
_LABELS_PATH = _DATA_DIR / "generated" / "search_labels.json"

MAX_QUERY_LENGTH = 200
MAX_WORDS = 24
# Recently worn means within this many days.
RECENT_WEAR_DAYS = 30

# Most specific first: an ambiguous word ("casual" is a formality, a style and an occasion) is
# shown, grouped and relaxed under the first facet it belongs to here, and matches any of them.
FACETS = (
    "type",
    "color",
    "material",
    "pattern",
    "fit",
    "season",
    "formality",
    "style",
    "subtype",
    "occasion",
)
# How much each facet counts when ranking, and the order relaxation gives them up in.
FACET_WEIGHT = {
    "type": 5,
    "subtype": 4,
    "color": 4,
    "material": 3,
    "pattern": 3,
    "fit": 2,
    "season": 2,
    "formality": 2,
    "style": 2,
    "occasion": 1,
}
KEYWORDS = ("favorite", "needs_wash", "never_worn", "worn_recently")

_KEYWORD_PHRASES = {
    "favorite": [
        "favorite",
        "favorites",
        "favourite",
        "favourites",
        "fav",
        "favs",
        "fave",
        "faves",
    ],
    "needs_wash": [
        "needs wash",
        "need wash",
        "needs washing",
        "need washing",
        "to wash",
        "dirty",
        "unwashed",
        "laundry",
    ],
    "never_worn": ["never worn", "unworn", "not worn", "not yet worn", "never been worn"],
    "worn_recently": ["worn recently", "recently worn"],
}
_NEGATORS = frozenset({"not", "without", "except", "excluding", "no"})
_STOPWORDS = frozenset(
    {"a", "an", "the", "and", "or", "for", "in", "of", "on", "to", "my", "with", "&", "|", "+"}
)

# Hyphens, underscores and slashes join the words of one vocabulary term ("light-blue").
_JOINERS = re.compile(r"[-_/\u2010-\u2015]+")
_WORD_EDGE_PUNCT = ".,;:!?()[]{}<>\"'`*~"
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff66-\uff9f]")
_HIRAGANA_ONLY = re.compile(r"^[\u3040-\u309f]+$")
_LEXEME = re.compile(r"\w+")
_TOKEN = re.compile(r'(-?)"([^"]*)"?|\S+')


def normalize(text: str) -> str:
    """The comparison form of a word or term: NFKC, casefolded, joiners as spaces."""
    text = unicodedata.normalize("NFKC", text.replace("\x00", "")).casefold()
    return " ".join(_JOINERS.sub(" ", text).split())


@dataclass(frozen=True)
class Match:
    facet: str
    value: str


@dataclass
class Term:
    """A vocabulary match: its displayed facet/value plus every facet the words also name."""

    facet: str
    value: str
    matches: tuple[Match, ...]
    text: str
    start: int
    end: int
    negated: bool = False
    corrected_from: str | None = None


@dataclass
class Keyword:
    keyword: str
    text: str
    start: int
    end: int
    negated: bool = False


@dataclass
class TextTerm:
    value: str
    start: int
    end: int
    exact: bool = False


@dataclass
class ParsedQuery:
    terms: list[Term] = field(default_factory=list)
    excluded_terms: list[Term] = field(default_factory=list)
    keywords: list[Keyword] = field(default_factory=list)
    text: list[TextTerm] = field(default_factory=list)
    phrases: list[TextTerm] = field(default_factory=list)
    excluded_text: list[TextTerm] = field(default_factory=list)

    @property
    def corrections(self) -> list[Term]:
        return [t for t in (*self.terms, *self.excluded_terms) if t.corrected_from]

    @property
    def is_empty(self) -> bool:
        return not (
            self.terms
            or self.excluded_terms
            or self.keywords
            or self.text
            or self.phrases
            or self.excluded_text
        )

    def facet_groups(self) -> dict[str, list[Term]]:
        groups: dict[str, list[Term]] = {}
        for term in self.terms:
            groups.setdefault(term.facet, []).append(term)
        return groups

    def to_dict(self) -> dict:
        def term_dict(t: Term) -> dict:
            return {
                "facet": t.facet,
                "value": t.value,
                "text": t.text,
                "start": t.start,
                "end": t.end,
                "corrected_from": t.corrected_from,
            }

        def text_dict(t: TextTerm) -> dict:
            return {"value": t.value, "start": t.start, "end": t.end, "exact": t.exact}

        return {
            "facets": [term_dict(t) for t in self.terms],
            "excluded": [term_dict(t) for t in self.excluded_terms]
            + [{**text_dict(t), "facet": "text", "text": t.value} for t in self.excluded_text],
            "keywords": [
                {
                    "keyword": k.keyword,
                    "negated": k.negated,
                    "text": k.text,
                    "start": k.start,
                    "end": k.end,
                }
                for k in self.keywords
            ],
            "text": [text_dict(t) for t in self.text],
            "phrases": [text_dict(t) for t in self.phrases],
            "corrections": [
                {
                    "from": t.corrected_from,
                    "to": t.value,
                    "facet": t.facet,
                    "start": t.start,
                    "end": t.end,
                }
                for t in self.corrections
            ],
        }


# --- The lexicon --------------------------------------------------------------------------------


def _facet_values() -> dict[str, tuple[str, ...]]:
    subtypes = tuple(dict.fromkeys(s for values in SUBTYPES.values() for s in values))
    return {
        "type": TYPES,
        "subtype": subtypes,
        "color": COLORS,
        "material": MATERIALS,
        "pattern": PATTERNS,
        "style": STYLES,
        "season": SEASONS,
        "fit": FITS,
        "formality": FORMALITY,
        "occasion": OCCASIONS,
    }


_LABEL_NAMESPACES = {
    "types": "type",
    "subtypes": "subtype",
    "colors": "color",
    "materials": "material",
    "patterns": "pattern",
    "styles": "style",
    "seasons": "season",
    "fits": "fit",
    "formalities": "formality",
    "occasions": "occasion",
}


def _load_localized_labels() -> dict[str, dict[str, dict[str, str]]]:
    """locale -> facet -> value -> label, or {} when the generated file is missing."""
    if not _LABELS_PATH.exists():
        return {}
    raw = json.loads(_LABELS_PATH.read_text()).get("labels", {})
    return {
        locale: {
            _LABEL_NAMESPACES[ns]: dict(labels)
            for ns, labels in namespaces.items()
            if ns in _LABEL_NAMESPACES
        }
        for locale, namespaces in raw.items()
    }


LOCALIZED_LABELS = _load_localized_labels()


class Lexicon:
    """Normalised phrase -> the (facet, value) pairs it names."""

    def __init__(self) -> None:
        values = _facet_values()
        english: dict[str, set[Match]] = {}

        def add(table: dict[str, set[Match]], phrase: str, facet: str, value: str) -> None:
            key = normalize(phrase)
            if key:
                table.setdefault(key, set()).add(Match(facet, value))

        for facet, facet_values in values.items():
            for value in facet_values:
                add(english, value, facet, value)
        for alias, colour in COLOR_ALIASES.items():
            add(english, alias, "color", colour)
        for facet, synonyms in _VOCABULARY.get("search_synonyms", {}).items():
            for synonym, value in synonyms.items():
                add(english, synonym, facet, value)
        for keyword, phrases in _KEYWORD_PHRASES.items():
            for phrase in phrases:
                add(english, phrase, "keyword", keyword)

        # A type is only ever a type: "dress" is not also the "dress" subtype of socks.
        for key, matches in english.items():
            if any(m.facet == "type" for m in matches):
                english[key] = {m for m in matches if m.facet in ("type", "keyword")}

        # Translated labels count only in the person's own language, so an English word that is
        # another language's label ("short" is French for shorts, "rock" German for skirt) keeps
        # its English meaning for everyone else. A label that is also an English term keeps the
        # English meaning.
        self.english: dict[str, frozenset[Match]] = {k: frozenset(v) for k, v in english.items()}
        self.localized: dict[str, dict[str, frozenset[Match]]] = {}
        for locale, facets in LOCALIZED_LABELS.items():
            table: dict[str, set[Match]] = {}
            for facet, labels in facets.items():
                known = set(values[facet])
                for value, label in labels.items():
                    if value in known:
                        add(table, label, facet, value)
            self.localized[locale] = {k: frozenset(v) for k, v in table.items() if k not in english}
        every = [self.english, *self.localized.values()]
        self.max_words = max(len(k.split()) for table in every for k in table)
        # Typo targets: single English words, long enough that a near miss is meaningful.
        self.typo_targets = sorted(k for k in english if " " not in k and len(k) >= 4)
        self.cjk_labels = {
            locale: sorted((k for k in table if _CJK.search(k)), key=lambda k: (-len(k), k))
            for locale, table in self.localized.items()
        }

    def term(self, phrase: str, locale: str | None) -> frozenset[Match] | None:
        found = self.english.get(phrase)
        if found is None and locale:
            found = self.localized.get(locale, {}).get(phrase)
        return found

    def lookup(self, phrase: str, locale: str | None = None) -> frozenset[Match] | None:
        for candidate in _plural_variants(phrase):
            found = self.term(candidate, locale)
            if found:
                return found
        return None


def _plural_variants(phrase: str) -> Iterable[str]:
    yield phrase
    head, _, last = phrase.rpartition(" ")
    prefix = f"{head} " if head else ""
    if len(last) <= 3:
        return
    if last.endswith("ies"):
        yield f"{prefix}{last[:-3]}y"
    if last.endswith("ves"):
        yield f"{prefix}{last[:-3]}f"
    if last.endswith("es"):
        yield f"{prefix}{last[:-2]}"
    if last.endswith("s") and not last.endswith("ss"):
        yield f"{prefix}{last[:-1]}"


LEXICON = Lexicon()


def _primary(matches: frozenset[Match]) -> Match:
    return min(
        matches,
        key=lambda m: (FACETS.index(m.facet) if m.facet in FACETS else -1, m.value),
    )


# --- Parsing ------------------------------------------------------------------------------------


@dataclass
class _Word:
    text: str
    start: int
    end: int
    negated: bool


def _tokenize(query: str) -> list[_Word | TextTerm]:
    """Words (split at hyphens, with their raw token's span) and quoted phrases."""
    units: list[_Word | TextTerm] = []
    for m in _TOKEN.finditer(query):
        if m.group(0).startswith(('"', '-"')) and m.group(2) is not None:
            phrase = " ".join(m.group(2).split())
            if phrase:
                units.append(
                    TextTerm(phrase, m.start(), m.end(), exact=True)
                    if not m.group(1)
                    else _NegatedPhrase(phrase, m.start(), m.end(), exact=True)
                )
            continue
        raw = m.group(0)
        negated = raw.startswith("-") and len(raw) > 1
        body = raw[1:] if negated else raw
        body = body.strip(_WORD_EDGE_PUNCT)
        parts = [p.strip(_WORD_EDGE_PUNCT) for p in normalize(body).split()]
        parts = [p for p in parts if p]
        if body and (not parts or not any(_LEXEME.search(p) for p in parts)):
            # Only symbols ("%", "_", "#"): no word to index, so it is matched as typed.
            if body not in _STOPWORDS:
                cls = _NegatedPhrase if negated else TextTerm
                units.append(cls(body, m.start(), m.end(), exact=True))
            continue
        for part in parts:
            units.append(_Word(part, m.start(), m.end(), negated))
    return units


class _NegatedPhrase(TextTerm):
    pass


# Ordinary words one letter from a vocabulary term, which mean something else ("short dress").
_NEVER_CORRECT = frozenset({"short", "long", "tall", "boxy", "silky"})


def _correct(word: str, known_words: frozenset[str]) -> str | None:
    if (
        len(word) < 4
        or not word.isalpha()
        or word in known_words
        or word in _STOPWORDS
        or word in _NEVER_CORRECT
    ):
        return None
    cutoff = 0.85 if len(word) < 6 else 0.8
    for candidate in difflib.get_close_matches(word, LEXICON.typo_targets, n=3, cutoff=cutoff):
        if candidate[0] == word[0] and abs(len(candidate) - len(word)) <= 2:
            return candidate
    return None


def parse_query(
    query: str | None, known_words: Iterable[str] = (), locale: str | None = None
) -> ParsedQuery:
    """Read a search box query into facets, keywords, exclusions and free text.

    `known_words` are the words of the person's own item names and brands; a word among them is
    never auto-corrected into a vocabulary term. `locale` adds that language's vocabulary labels.
    """
    parsed = ParsedQuery()
    if not query:
        return parsed
    query = query.replace("\x00", "")[:MAX_QUERY_LENGTH]
    known = frozenset(normalize(w) for w in known_words)
    units = _tokenize(query)

    words_seen = 0
    i = 0
    pending_neg: int | None = None  # start offset of a "not"/"without" waiting for its term
    while i < len(units) and words_seen < MAX_WORDS:
        unit = units[i]
        if isinstance(unit, TextTerm):
            negated = isinstance(unit, _NegatedPhrase) or pending_neg is not None
            start = pending_neg if pending_neg is not None else unit.start
            term = TextTerm(unit.value, start, unit.end, exact=True)
            (parsed.excluded_text if negated else parsed.phrases).append(term)
            pending_neg = None
            i += 1
            words_seen += 1
            continue

        # Longest vocabulary phrase starting here, over words not separately negated.
        found = None
        for length in range(min(LEXICON.max_words, len(units) - i), 0, -1):
            span = units[i : i + length]
            if any(not isinstance(u, _Word) for u in span):
                continue
            if any(u.negated != unit.negated and u.start != unit.start for u in span[1:]):
                continue
            matches = LEXICON.lookup(" ".join(u.text for u in span), locale)
            if matches:
                found = (length, matches)
                break

        negated = unit.negated or pending_neg is not None
        start = pending_neg if pending_neg is not None else unit.start

        if found:
            length, matches = found
            end = units[i + length - 1].end
            text = query[unit.start : end]
            _add_match(parsed, matches, text, start, end, negated)
            pending_neg = None
            i += length
            words_seen += length
            continue

        if unit.text in _NEGATORS and pending_neg is None:
            # A trailing "not" is a query still being typed; it waits for its term.
            pending_neg = unit.start if i + 1 < len(units) else None
            i += 1
            continue
        if unit.text in _STOPWORDS and pending_neg is None:
            i += 1
            continue

        if _CJK.search(unit.text):
            _scan_cjk(parsed, unit, start, negated, locale)
        else:
            corrected = _correct(unit.text, known)
            if corrected:
                matches = LEXICON.english[corrected]
                _add_match(
                    parsed,
                    matches,
                    query[unit.start : unit.end],
                    start,
                    unit.end,
                    negated,
                    corrected_from=unit.text,
                )
            else:
                _add_text(parsed, unit.text, start, unit.end, negated)
        pending_neg = None
        i += 1
        words_seen += 1

    return parsed


def _add_match(
    parsed: ParsedQuery,
    matches: frozenset[Match],
    text: str,
    start: int,
    end: int,
    negated: bool,
    corrected_from: str | None = None,
) -> None:
    primary = _primary(matches)
    if primary.facet == "keyword":
        if not any(k.keyword == primary.value for k in parsed.keywords):
            parsed.keywords.append(Keyword(primary.value, text, start, end, negated))
        return
    facet_matches = tuple(sorted((m for m in matches if m.facet != "keyword"), key=_facet_order))
    term = Term(
        primary.facet, primary.value, facet_matches, text, start, end, negated, corrected_from
    )
    target = parsed.excluded_terms if negated else parsed.terms
    if not any(t.facet == term.facet and t.value == term.value for t in target):
        target.append(term)


def _facet_order(m: Match) -> tuple[int, str]:
    return (FACETS.index(m.facet), m.value)


def _add_text(parsed: ParsedQuery, word: str, start: int, end: int, negated: bool) -> None:
    if not _LEXEME.search(word):
        return
    target = parsed.excluded_text if negated else parsed.text
    if not any(t.value == word for t in target):
        target.append(TextTerm(word, start, end))


def _scan_cjk(
    parsed: ParsedQuery, unit: _Word, start: int, negated: bool, locale: str | None
) -> None:
    """CJK queries need not have spaces: find translated labels inside the word."""
    word = unit.text
    leftover = ""
    pos = 0
    pieces: list[str] = []
    while pos < len(word):
        labels = LEXICON.cjk_labels.get(locale or "", ())
        label = next((lbl for lbl in labels if word.startswith(lbl, pos)), None)
        if label:
            pieces.append(leftover)
            leftover = ""
            _add_match(parsed, LEXICON.localized[locale][label], label, start, unit.end, negated)
            pos += len(label)
        else:
            leftover += word[pos]
            pos += 1
    pieces.append(leftover)
    for piece in pieces:
        # Kana-only leftovers between labels are particles and okurigana (黒い, の), not search text.
        if piece and not _HIRAGANA_ONLY.match(piece):
            _add_text(parsed, piece, start, unit.end, negated)


# --- SQL ----------------------------------------------------------------------------------------

# The weighted document free text is matched against. Kept as literal SQL, without bound
# parameters, so it is the same expression migration e8f1a2b3c4d5 indexes (ix_clothing_items_search);
# test_item_search checks the two stay identical.
SEARCH_DOCUMENT_SQL = (
    "setweight(to_tsvector('simple'::regconfig, coalesce(name, '')), 'A') || "
    "setweight(to_tsvector('simple'::regconfig, coalesce(brand, '')), 'B') || "
    "setweight(to_tsvector('simple'::regconfig, "
    "coalesce(subtype, '') || ' ' || coalesce(type, '')), 'C') || "
    "setweight(to_tsvector('simple'::regconfig, "
    "coalesce(notes, '') || ' ' || coalesce(ai_description, '')), 'D') || "
    "setweight(jsonb_to_tsvector('simple'::regconfig, coalesce(tags, '{}'::jsonb), "
    "'[\"string\"]'::jsonb), 'D')"
)
_DOCUMENT = literal_column(f"({SEARCH_DOCUMENT_SQL})")
_ALL_SEASON = "all-season"


def _prefix_tsquery(word: str) -> str | None:
    lexemes = _LEXEME.findall(word.casefold())
    return " & ".join(f"{lexeme}:*" for lexeme in lexemes) or None


def _or_tsquery(words: Iterable[str]) -> str | None:
    parts = [q for q in (_prefix_tsquery(w) for w in words) if q]
    return " | ".join(f"({p})" for p in parts) or None


def _coalesced(predicate: ColumnElement[bool]) -> ColumnElement[bool]:
    """NULL as false, so NOT of a predicate over an empty column still keeps the row."""
    return func.coalesce(predicate, false())


def _facet_predicate(facet: str, values: list[str]) -> ColumnElement[bool]:
    item = ClothingItem
    if facet == "type":
        return item.type.in_(values)
    if facet == "subtype":
        return func.replace(func.lower(item.subtype), " ", "-").in_(values)
    if facet == "color":
        return or_(item.colors.overlap(values), item.primary_color.in_(values))
    if facet == "material":
        return func.lower(item.material).in_(values)
    if facet == "pattern":
        return func.lower(item.pattern).in_(values)
    if facet == "style":
        return item.style.overlap(values)
    if facet == "season":
        seasons = list(values)
        if any(v != _ALL_SEASON for v in values):
            seasons.append(_ALL_SEASON)
        return item.season.overlap(seasons)
    if facet == "fit":
        return func.lower(item.tags["fit"].astext).in_(values)
    if facet == "formality":
        return item.formality.in_(values)
    if facet == "occasion":
        # Items carry no occasion, so an occasion means the formality range it is dressed for.
        formalities = sorted({f for v in values for f in OCCASION_FORMALITY.get(v, ())})
        return item.formality.in_(formalities)
    raise ValueError(f"unknown facet {facet}")


def _term_predicate(term: Term) -> ColumnElement[bool]:
    by_facet: dict[str, list[str]] = {}
    for m in term.matches:
        by_facet.setdefault(m.facet, []).append(m.value)
    return or_(*(_facet_predicate(f, v) for f, v in by_facet.items()))


def _keyword_predicate(keyword: str, today: date) -> ColumnElement[bool]:
    item = ClothingItem
    if keyword == "favorite":
        return item.favorite.is_(True)
    if keyword == "needs_wash":
        return item.needs_wash.is_(True)
    if keyword == "never_worn":
        return func.coalesce(item.wear_count, 0) == 0
    if keyword == "worn_recently":
        return item.last_worn_at >= today - timedelta(days=RECENT_WEAR_DAYS)
    raise ValueError(f"unknown keyword {keyword}")


def _word_predicate(word: str) -> ColumnElement[bool]:
    """A free word: a prefix of any indexed word, or a close trigram match on name or brand.

    `<%` (word similarity, 0.6) finds a word inside a longer name; `%` (whole-string similarity,
    0.3) also forgives swapped letters in a short brand ("patagnoia"). Both use the trgm indexes.
    """
    tsquery = _prefix_tsquery(word)
    options = [
        literal(word).op("<%")(ClothingItem.name),
        literal(word).op("<%")(ClothingItem.brand),
    ]
    if len(word) >= 4:
        options += [
            literal(word).op("%")(ClothingItem.name),
            literal(word).op("%")(ClothingItem.brand),
        ]
    if tsquery:
        options.insert(0, _DOCUMENT.op("@@")(func.to_tsquery(literal_column("'simple'"), tsquery)))
    return or_(*options)


def _phrase_predicate(phrase: str) -> ColumnElement[bool]:
    pattern = contains_pattern(phrase)
    columns = (
        ClothingItem.name,
        ClothingItem.brand,
        ClothingItem.notes,
        ClothingItem.ai_description,
        ClothingItem.subtype,
        ClothingItem.type,
    )
    return or_(*(c.ilike(pattern, escape="\\") for c in columns))


def _excluded_text_predicate(term: TextTerm) -> ColumnElement[bool]:
    if term.exact:
        return _phrase_predicate(term.value)
    tsquery = _prefix_tsquery(term.value)
    if not tsquery:
        return false()
    return _DOCUMENT.op("@@")(func.to_tsquery(literal_column("'simple'"), tsquery))


@dataclass
class SearchPlan:
    parsed: ParsedQuery
    # Every condition must hold: what the list shows and what bulk actions act on.
    strict: list[ColumnElement[bool]]
    # Hard filters plus "any positive condition", for the close-matches fallback; None when
    # relaxing could not find anything the strict query does not.
    relaxed: list[ColumnElement[bool]] | None
    score: ColumnElement


def build_search(parsed: ParsedQuery, today: date) -> SearchPlan:
    hard: list[ColumnElement[bool]] = []
    for kw in parsed.keywords:
        predicate = _coalesced(_keyword_predicate(kw.keyword, today))
        hard.append(not_(predicate) if kw.negated else predicate)
    for term in parsed.excluded_terms:
        hard.append(not_(_coalesced(_term_predicate(term))))
    for text_term in parsed.excluded_text:
        hard.append(not_(_coalesced(_excluded_text_predicate(text_term))))

    # (predicate, weight) for everything the query asks to be present.
    positive: list[tuple[ColumnElement[bool], int]] = []
    for facet, terms in parsed.facet_groups().items():
        positive.append((or_(*(_term_predicate(t) for t in terms)), FACET_WEIGHT[facet] * 10))
    for word in parsed.text:
        positive.append((_word_predicate(word.value), 6))
    for phrase in parsed.phrases:
        positive.append((_phrase_predicate(phrase.value), 8))

    strict = hard + [p for p, _ in positive]
    relaxed = hard + [or_(*(p for p, _ in positive))] if len(positive) > 1 else None

    score: ColumnElement = literal(0.0, Float)
    for predicate, weight in positive:
        score = score + case((_coalesced(predicate), float(weight)), else_=0.0)
    # The item's own main colour ranks above a colour it only has a touch of.
    colours = [t.value for t in parsed.terms if t.facet == "color"]
    if colours:
        score = score + case((ClothingItem.primary_color.in_(colours), 3.0), else_=0.0)
    words = [w.value for w in parsed.text]
    or_query = _or_tsquery(words)
    if or_query:
        score = score + cast(
            func.ts_rank(_DOCUMENT, func.to_tsquery(literal_column("'simple'"), or_query)), Float
        ) * literal(10.0, Float)
        text = " ".join(words)
        score = score + func.greatest(
            func.word_similarity(text, func.coalesce(ClothingItem.name, "")),
            func.word_similarity(text, func.coalesce(ClothingItem.brand, "")),
        ) * literal(5.0, Float)

    return SearchPlan(parsed=parsed, strict=strict or [true()], relaxed=relaxed, score=score)


def known_words_from(values: Iterable[str | None]) -> set[str]:
    words: set[str] = set()
    for value in values:
        if value:
            words.update(normalize(w) for w in _LEXEME.findall(value))
    return words


# --- Autocomplete -------------------------------------------------------------------------------


def label_for(facet: str, value: str, locale: str | None) -> str | None:
    if not locale:
        return None
    return LOCALIZED_LABELS.get(locale, {}).get(facet, {}).get(value)


def vocabulary_suggestions(
    prefix: str, counts: dict[tuple[str, str], int], locale: str | None, limit: int
) -> list[dict]:
    """Vocabulary terms the wardrobe actually has, whose name, alias or label starts with prefix."""
    key = normalize(prefix)
    if not key:
        return []
    ranked: list[tuple[int, int, str, dict]] = []
    for (facet, value), count in counts.items():
        if count <= 0:
            continue
        names = [normalize(value)]
        if facet == "color":
            names += [normalize(a) for a, c in COLOR_ALIASES.items() if c == value]
        for synonym, target in _VOCABULARY.get("search_synonyms", {}).get(facet, {}).items():
            if target == value:
                names.append(normalize(synonym))
        label = label_for(facet, value, locale)
        if label:
            names.append(normalize(label))
        best = None
        for name in names:
            if name.startswith(key):
                best = 0 if best is None else min(best, 0)
            elif any(part.startswith(key) for part in name.split()[1:]):
                best = 1 if best is None else min(best, 1)
        if best is None:
            continue
        ranked.append(
            (
                best,
                -count,
                value,
                {
                    "kind": facet,
                    "value": value,
                    "text": label or value.replace("-", " "),
                    "count": count,
                },
            )
        )
    ranked.sort(key=lambda r: r[:3])
    return [r[3] for r in ranked[:limit]]


def free_suggestions(prefix: str, rows: Iterable[tuple[str, str, int]], limit: int) -> list[dict]:
    """Brands and names (kind, text, count) whose words start with prefix."""
    key = normalize(prefix)
    if not key:
        return []
    ranked = []
    for kind, text, count in rows:
        norm = normalize(text)
        if norm.startswith(key):
            rank = 0
        elif any(w.startswith(key) for w in norm.split()[1:]):
            rank = 1
        else:
            continue
        ranked.append(
            (rank, -count, norm, {"kind": kind, "value": text, "text": text, "count": count})
        )
    ranked.sort(key=lambda r: r[:3])
    return [r[3] for r in ranked[:limit]]


__all__ = [
    "FACETS",
    "KEYWORDS",
    "LEXICON",
    "LOCALIZED_LABELS",
    "ParsedQuery",
    "SEARCH_DOCUMENT_SQL",
    "SearchPlan",
    "build_search",
    "free_suggestions",
    "known_words_from",
    "parse_query",
    "vocabulary_suggestions",
]
