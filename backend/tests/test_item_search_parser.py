"""The wardrobe search query parser: pure Python, no database."""

import pytest

from app.services.item_search import LEXICON, normalize, parse_query


def facets(query: str, **kwargs) -> list[tuple[str, str]]:
    return [(t.facet, t.value) for t in parse_query(query, **kwargs).terms]


def excluded(query: str) -> list[tuple[str, str]]:
    parsed = parse_query(query)
    return [(t.facet, t.value) for t in parsed.excluded_terms] + [
        ("text", t.value) for t in parsed.excluded_text
    ]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("light blue shirt", [("color", "light-blue"), ("type", "shirt")]),
        ("light-blue", [("color", "light-blue")]),
        ("t shirt", [("type", "t-shirt")]),
        ("T-Shirt", [("type", "t-shirt")]),
        ("button down", [("subtype", "button-down")]),
        ("polka dots", [("pattern", "polka-dot")]),
        ("no-show socks", [("subtype", "no-show"), ("type", "socks")]),
        ("denim jacket", [("subtype", "denim-jacket")]),
        ("denim", [("material", "denim")]),
    ],
)
def test_multi_word_phrases_match_before_single_words(query, expected):
    assert facets(query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("grey", [("color", "gray")]),
        ("charcoal", [("color", "gray")]),
        ("dark blue", [("color", "navy")]),
        ("tee", [("type", "t-shirt")]),
        ("trainers", [("type", "sneakers")]),
        ("autumn", [("season", "fall")]),
        ("stripes", [("pattern", "striped")]),
        ("skinny", [("fit", "slim")]),
    ],
)
def test_aliases_and_synonyms(query, expected):
    assert facets(query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("shirts", [("type", "shirt")]),
        ("dresses", [("type", "dress")]),
        ("hoodies", [("type", "hoodie")]),
        ("scarves", [("type", "scarf")]),
        ("tank tops", [("type", "tank-top")]),
        ("jean", [("type", "jeans")]),
    ],
)
def test_plurals_and_singulars(query, expected):
    assert facets(query) == expected


def test_or_within_a_facet_and_across_facets():
    parsed = parse_query("black or navy linen shirt")
    groups = parsed.facet_groups()
    assert [t.value for t in groups["color"]] == ["black", "navy"]
    assert [t.value for t in groups["material"]] == ["linen"]
    assert [t.value for t in groups["type"]] == ["shirt"]
    assert parsed.text == []


def test_ambiguous_word_is_shown_under_its_first_facet_and_matches_all():
    (term,) = parse_query("casual").terms
    assert term.facet == "formality"
    assert {m.facet for m in term.matches} == {"formality", "style", "occasion"}


def test_a_type_is_never_also_a_subtype():
    (term,) = parse_query("dress").terms
    assert {(m.facet, m.value) for m in term.matches} == {("type", "dress")}


@pytest.mark.parametrize(
    ("query", "expected_terms", "expected_excluded"),
    [
        ("jeans -black", [("type", "jeans")], [("color", "black")]),
        ("jeans not black", [("type", "jeans")], [("color", "black")]),
        ("dress without floral", [("type", "dress")], [("pattern", "floral")]),
        ("not light blue", [], [("color", "light-blue")]),
        ("-light-blue shirt", [("type", "shirt")], [("color", "light-blue")]),
        ("shirt -logo", [("type", "shirt")], [("text", "logo")]),
        ('shirt -"slim fit"', [("type", "shirt")], [("text", "slim fit")]),
    ],
)
def test_exclusions(query, expected_terms, expected_excluded):
    assert facets(query) == expected_terms
    assert excluded(query) == expected_excluded


def test_trailing_not_waits_for_its_term():
    parsed = parse_query("black not")
    assert facets("black not") == [("color", "black")]
    assert parsed.text == [] and parsed.excluded_terms == []


def test_quotes_are_literal_and_not_vocabulary():
    parsed = parse_query('"black tie" levis')
    assert parsed.terms == []
    assert [(p.value, p.exact) for p in parsed.phrases] == [("black tie", True)]
    assert [t.value for t in parsed.text] == ["levis"]


def test_quoted_word_is_never_corrected():
    parsed = parse_query('"jens"')
    assert parsed.terms == [] and parsed.corrections == []
    assert [p.value for p in parsed.phrases] == ["jens"]


@pytest.mark.parametrize(
    ("query", "keyword", "negated"),
    [
        ("favourite", "favorite", False),
        ("favorites", "favorite", False),
        ("needs wash", "needs_wash", False),
        ("dirty", "needs_wash", False),
        ("never worn", "never_worn", False),
        ("unworn", "never_worn", False),
        ("not worn", "never_worn", False),
        ("worn recently", "worn_recently", False),
        ("-favorite", "favorite", True),
        ("not dirty", "needs_wash", True),
    ],
)
def test_keywords(query, keyword, negated):
    parsed = parse_query(query)
    assert [(k.keyword, k.negated) for k in parsed.keywords] == [(keyword, negated)]
    assert parsed.terms == [] and parsed.text == []


@pytest.mark.parametrize(
    ("typo", "facet", "value"),
    [
        ("jens", "type", "jeans"),
        ("cardigam", "type", "cardigan"),
        ("linnen", "material", "linen"),
        ("sweter", "type", "sweater"),
        ("cotten", "material", "cotton"),
    ],
)
def test_typos_are_corrected_to_vocabulary(typo, facet, value):
    parsed = parse_query(typo)
    assert [(t.facet, t.value, t.corrected_from) for t in parsed.terms] == [(facet, value, typo)]
    assert parsed.text == []


def test_a_brand_the_person_owns_is_not_corrected():
    # "Jens" is a brand in this wardrobe, so it is searched as text rather than read as jeans.
    parsed = parse_query("jens", known_words={"jens"})
    assert parsed.terms == [] and parsed.corrections == []
    assert [t.value for t in parsed.text] == ["jens"]


@pytest.mark.parametrize("word", ["short", "levis", "zara", "uniqlo", "pockets", "bench", "court"])
def test_real_words_are_not_mangled(word):
    parsed = parse_query(word)
    assert parsed.terms == []
    assert [t.value for t in parsed.text] == [word]


def test_free_text_is_what_the_vocabulary_does_not_know():
    parsed = parse_query("navy patagonia fleece with pockets")
    assert facets("navy patagonia fleece with pockets") == [
        ("color", "navy"),
        ("material", "fleece"),
    ]
    assert [t.value for t in parsed.text] == ["patagonia", "pockets"]


def test_spans_point_back_into_the_query():
    query = 'navy -red "blue oxford" jens favourite'
    parsed = parse_query(query)
    spans = {
        "navy": parsed.terms[0],
        "-red": parsed.excluded_terms[0],
        '"blue oxford"': parsed.phrases[0],
        "jens": parsed.terms[1],
        "favourite": parsed.keywords[0],
    }
    for text, item in spans.items():
        assert query[item.start : item.end] == text


def test_not_spans_include_the_negator():
    query = "shirt not light blue"
    (term,) = parse_query(query).excluded_terms
    assert query[term.start : term.end] == "not light blue"


def test_localized_labels_match_only_in_that_language():
    assert facets("schwarz jeans", locale="de") == [("color", "black"), ("type", "jeans")]
    assert facets("schwarz", locale="en") == []
    # "short" is French for shorts, and only that.
    assert facets("short", locale="fr") == [("type", "shorts")]
    assert facets("short", locale="en") == []


def test_cjk_labels_are_found_without_spaces():
    assert facets("黒いジーンズ", locale="ja") == [("color", "black"), ("type", "jeans")]
    assert parse_query("黒いジーンズ", locale="ja").text == []


def test_empty_and_odd_input():
    assert parse_query(None).is_empty
    assert parse_query("   ").is_empty
    assert parse_query("the and or").is_empty
    assert parse_query("\x00").is_empty
    assert parse_query("100%").text[0].value == "100%"
    # Symbols alone have no word to index, so they are matched literally.
    assert [(p.value, p.exact) for p in parse_query("%").phrases] == [("%", True)]
    assert [p.value for p in parse_query("_").phrases] == ["_"]
    assert parse_query("!").is_empty
    # Very long input is cut rather than refused.
    assert len(parse_query("shirt " * 500).terms) == 1


def test_lexicon_keys_are_normalized():
    for key in list(LEXICON.english)[:50]:
        assert normalize(key) == key
