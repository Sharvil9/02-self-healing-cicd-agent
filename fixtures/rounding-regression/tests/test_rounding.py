import pytest
from rounding import nearest_ten


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-15, -20),
        (-5, -10),
        (-14, -10),
        (0, 0),
        (5, 10),
        (15, 20),
        (10**18 + 5, 10**18 + 10),
        (-(10**18 + 5), -(10**18 + 10)),
    ],
)
def test_rounds_signed_integers_exactly(value: int, expected: int) -> None:
    result = nearest_ten(value)
    assert type(result) is int
    assert result == expected
