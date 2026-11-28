from stock import units_to_reserve

cases = ((12, 0, 4, 0), (4, 8, 4, 0), (21, 17, 5, 16), (20, 9, 0, 9))
for on_hand, requested, safety_stock, expected in cases:
    reserved = units_to_reserve(on_hand, requested, safety_stock)
    assert type(reserved) is int
    assert reserved == expected
print("independent reservation oracle: 4 consistent cases passed")
