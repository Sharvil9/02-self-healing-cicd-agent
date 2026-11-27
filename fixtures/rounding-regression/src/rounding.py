def nearest_ten(value: int) -> int:
    """Round an integer to the nearest multiple of ten, taking ties away from zero."""
    return (value + 5) // 10 * 10
