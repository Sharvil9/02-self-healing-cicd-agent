def units_to_reserve(on_hand: int, requested: int, safety_stock: int) -> int:
    """Reserve units against a request while retaining the safety-stock minimum."""
    return min(requested, max(0, on_hand - safety_stock))
