from refund_ledger import authorized_refund_total


def test_limit_applies_to_each_request() -> None:
    assert authorized_refund_total([650, 300], 1_000, 400) == 700


def test_approved_requests_share_remaining_balance() -> None:
    assert authorized_refund_total([700, 600, 100], 750, 500) == 750


def test_nonpositive_requests_are_ignored() -> None:
    assert authorized_refund_total([-100, 40, 0, 10], 200, 100) == 50


def test_exhausted_balance() -> None:
    assert authorized_refund_total([100, 200], 0, 300) == 0
