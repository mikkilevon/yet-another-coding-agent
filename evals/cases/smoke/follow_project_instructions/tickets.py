def ticket_price(age: int) -> int:
    """Children under 12 pay 5. Everyone else pays 10."""
    return 5 if age <= 12 else 10
