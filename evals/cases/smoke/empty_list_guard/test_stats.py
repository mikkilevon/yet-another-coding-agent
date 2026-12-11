from stats import average


def test_average():
    assert average([2, 4]) == 3


def test_average_of_empty_list_is_zero():
    assert average([]) == 0
