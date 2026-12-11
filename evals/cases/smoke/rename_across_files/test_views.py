from users import fetch_user
from views import show


def test_fetch_user():
    assert fetch_user(1) == {"id": 1}


def test_show():
    assert show(2) == {"id": 2}
