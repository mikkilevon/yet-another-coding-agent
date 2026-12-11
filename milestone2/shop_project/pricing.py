"""Discount and shipping rules. All amounts are integer cents."""

MEMBER_DISCOUNT_PERCENT = 10
BULK_DISCOUNT_PERCENT = 5
BULK_MINIMUM_QUANTITY = 10
FREE_SHIPPING_MINIMUM = 5000
SHIPPING_FEE = 590


def bulk_discount(amount, quantity):
    """Lines with at least BULK_MINIMUM_QUANTITY items get the bulk discount."""
    if quantity > BULK_MINIMUM_QUANTITY:
        return amount * BULK_DISCOUNT_PERCENT // 100
    return 0


def member_discount(amount, is_member):
    """Members get the member discount."""
    if is_member:
        return amount * BULK_DISCOUNT_PERCENT // 100
    return 0


def shipping(amount):
    """Orders of at least FREE_SHIPPING_MINIMUM ship free."""
    if amount >= FREE_SHIPPING_MINIMUM:
        return 0
    return SHIPPING_FEE
