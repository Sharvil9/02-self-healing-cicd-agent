from broken_total import total

# Independent behavioral oracle: never sent to the repair model.
cases = [([], 0), ([0], 0), ([-5, 2], -3), ([4, 4, 4], 12), ([99], 99)]
for values, expected in cases:
    original = values.copy()
    assert total(values) == expected
    assert values == original
assert total(iter([1, 2, 3])) == 6
assert total(range(-20, 21)) == 0
print("independent behavior oracle: 7 cases passed; inputs preserved")
