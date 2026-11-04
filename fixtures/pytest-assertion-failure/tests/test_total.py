from broken_total import total


def test_total_sums_all_values() -> None:
    assert total([2, 3, 5]) == 10
