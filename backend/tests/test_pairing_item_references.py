import pytest

from app.utils.prompts import replace_item_references

LABELS = {1: "the navy chinos", 3: "the white sneakers", 4: "Oxford shirt"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Item 3 adds a crisp contrast", "The white sneakers adds a crisp contrast"),
        ("Pairs with item #3 and [1].", "Pairs with the white sneakers and the navy chinos."),
        ("Item 1 and Item 4 match", "The navy chinos and Oxford shirt match"),
        ("Navy (Item 3) grounds it", "Navy (the white sneakers) grounds it"),
        ("Works with Item 9, nicely", "Works with, nicely"),
        ("No numbers here", "No numbers here"),
        ("Wear it to 3 events", "Wear it to 3 events"),
    ],
)
def test_item_numbers_become_descriptions(text, expected):
    assert replace_item_references(text, LABELS) == expected


def test_non_text_passes_through():
    assert replace_item_references(None, LABELS) is None
    assert replace_item_references(3, LABELS) == 3
