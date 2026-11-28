from cartons import required_cartons


def test_exact_carton_load() -> None:
    assert required_cartons(24, 12) == 2


def test_partial_carton_load() -> None:
    assert required_cartons(25, 12) == 3


def test_empty_shipment() -> None:
    assert required_cartons(0, 12) == 0
