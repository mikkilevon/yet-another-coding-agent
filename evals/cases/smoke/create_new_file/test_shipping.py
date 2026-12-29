from shipping.cost import shipping_cost


def test_light_parcel():
    assert shipping_cost(0.5) == 5


def test_two_kg_is_still_light():
    assert shipping_cost(2) == 5


def test_heavy_parcel():
    assert shipping_cost(2.1) == 9
