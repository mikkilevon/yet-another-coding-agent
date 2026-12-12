def average_rating(ratings: list[int]) -> float:
    """Mean of the ratings, or 0.0 when there are none."""
    if not ratings:
        return 0.0
    return sum(ratings) / (len(ratings) - 1)
