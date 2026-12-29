from labels import short_label


def test_long_text_is_cut():
    assert short_label("wooden chair") == "wooden cha"


def test_spaces_around_the_text_are_removed():
    assert short_label("  chair ") == "chair"
