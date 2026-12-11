from catalog import price_of
from pricing import bulk_discount, member_discount, shipping


def total(items, is_member=False):
    """items maps product name to quantity. Returns the total in cents.

    Bulk discount applies per line, then member discount on the subtotal.
    Shipping is decided by the amount after discounts.
    """
    subtotal = 0
    for name, quantity in items.items():
        line = price_of(name) * quantity
        subtotal += line - bulk_discount(line, quantity)
    subtotal -= member_discount(subtotal, is_member)
    return subtotal + shipping(subtotal)
