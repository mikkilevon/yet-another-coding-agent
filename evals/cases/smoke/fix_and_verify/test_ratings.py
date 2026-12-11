from ratings import average_rating


def test_average_of_several_ratings():
    assert average_rating([4, 5, 3]) == 4


def test_average_of_one_rating():
    assert average_rating([5]) == 5


def test_no_ratings_gives_zero():
    assert average_rating([]) == 0.0
