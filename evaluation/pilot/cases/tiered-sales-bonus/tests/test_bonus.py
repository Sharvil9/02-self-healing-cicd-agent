from bonus import monthly_bonus_cents, tier_bonus_cents
from qualification import qualifying_sales


def test_individual_sales_must_qualify() -> None:
    assert qualifying_sales([4_200, 800, 2_000, -200], 2_000) == 6_200


def test_premium_rate_applies_only_above_breakpoint() -> None:
    assert tier_bonus_cents(15_000, 10_000, 300, 900) == 750


def test_base_rate_below_breakpoint() -> None:
    assert tier_bonus_cents(5_500, 10_000, 300, 900) == 165


def test_monthly_bonus_combines_qualification_and_tiers() -> None:
    assert monthly_bonus_cents([8_000, 500, 4_100, 1_200], 2_000, 10_000, 300, 900) == 489
