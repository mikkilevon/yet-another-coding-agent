from tickets import ticket_price


def test_child():
    assert ticket_price(11) == 5


def test_twelve_is_not_a_child():
    assert ticket_price(12) == 10
