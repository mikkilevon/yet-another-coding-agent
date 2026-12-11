from temps import celsius_to_f


def test_boiling_point():
    assert celsius_to_f(100) == 200
