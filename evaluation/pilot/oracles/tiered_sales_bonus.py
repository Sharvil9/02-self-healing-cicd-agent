from bonus import monthly_bonus_cents, tier_bonus_cents
from qualification import qualifying_sales

# Each tier is individually less than one cent, but together they earn a cent.
assert tier_bonus_cents(3, 1, 3_333, 3_334) == 1
assert tier_bonus_cents(10_000, 10_000, 250, 750) == 250
assert tier_bonus_cents(10_000, 0, 250, 750) == 750
assert qualifying_sales([1, 2, 3], 2) == 5
assert monthly_bonus_cents([], 50, 1_000, 300, 500) == 0
sales = [12_000, 1, 1_000, -1_500]
assert monthly_bonus_cents(sales, 1_000, 11_000, 500, 1_800) == 910
assert sales == [12_000, 1, 1_000, -1_500]
print("independent bonus oracle: 6 cases passed; inputs preserved")
