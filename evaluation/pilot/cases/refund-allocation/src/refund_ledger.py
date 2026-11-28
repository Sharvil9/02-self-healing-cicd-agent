def authorized_refund_total(
    requests_cents: list[int],
    remaining_balance_cents: int,
    per_request_limit_cents: int,
) -> int:
    """Cap each positive request, then cap the combined amount at the remaining balance.

    Balance and limit are nonnegative. Nonpositive requests are ignored.
    """
    total_cents = 0
    for requested_cents in requests_cents:
        if requested_cents > 0:
            total_cents += requested_cents
    return min(total_cents, remaining_balance_cents, per_request_limit_cents)
