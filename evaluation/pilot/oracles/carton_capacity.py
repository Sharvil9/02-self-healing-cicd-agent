from cartons import required_cartons

cases = (
    (0, 7, 0),
    (1, 2, 1),
    (9, 4, 3),
    (99, 10, 10),
    (100, 10, 10),
    (1_000_000_000_001, 100, 10_000_000_001),
)
for units, capacity, expected in cases:
    quantity = required_cartons(units, capacity)
    assert type(quantity) is int
    assert quantity == expected
print("independent carton oracle: 6 cases passed")
