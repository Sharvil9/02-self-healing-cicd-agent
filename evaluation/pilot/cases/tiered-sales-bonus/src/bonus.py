from qualification import qualifying_sales


def tier_bonus_cents(
    qualified_cents: int,
    breakpoint_cents: int,
    base_bps: int,
    premium_bps: int,
) -> int:
    """Apply the base rate through the breakpoint and the premium rate above it.

    Rates are basis points. Round the combined bonus down once to whole cents.
    """
    rate_bps = base_bps
    if qualified_cents > breakpoint_cents:
        rate_bps = premium_bps
    return qualified_cents * rate_bps // 10_000


def monthly_bonus_cents(
    sales_cents: list[int],
    minimum_sale_cents: int,
    breakpoint_cents: int,
    base_bps: int,
    premium_bps: int,
) -> int:
    """Calculate the bonus on qualifying sales for a single statement month."""
    qualified_cents = qualifying_sales(sales_cents, minimum_sale_cents)
    return tier_bonus_cents(qualified_cents, breakpoint_cents, base_bps, premium_bps)
