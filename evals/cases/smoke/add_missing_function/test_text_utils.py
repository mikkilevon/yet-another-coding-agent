from text_utils import slugify, trim


def test_trim():
    assert trim(" x ") == "x"


def test_slugify():
    assert slugify("Hello World!") == "hello-world"
    assert slugify("  a  b ") == "a-b"
