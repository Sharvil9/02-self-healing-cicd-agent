from stock import units_to_reserve


def test_regular_order_reservation() -> None:
    assert units_to_reserve(12, 4, 3) == 4


def test_combined_priority_and_safety_stock_contract() -> None:
    requested = 7
    on_hand = 5
    safety_stock = 2
    reserved = units_to_reserve(on_hand, requested, safety_stock)
    assert type(reserved) is int
    assert reserved >= min(requested, on_hand), "priority orders fill against all on-hand units"
    assert on_hand - reserved >= safety_stock, "every order must preserve safety stock"
