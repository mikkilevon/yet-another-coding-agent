"""Product prices in cents."""

PRICES = {"apple": 50, "bread": 300, "cheese": 800, "coffee": 1200}


def price_of(name):
    return PRICES[name]
