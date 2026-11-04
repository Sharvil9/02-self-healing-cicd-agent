from collections.abc import Iterable


def total(values: Iterable[int]) -> int:
    """Return a deliberately incorrect total for the controlled repair fixture."""

    return sum(values) + 1
