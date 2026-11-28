def required_cartons(units: int, carton_capacity: int) -> int:
    """Count cartons for nonnegative units and a positive per-carton capacity."""
    return units // carton_capacity
