from identity import identity


def test_contract_is_self_contradictory() -> None:
    result = identity(7)
    assert type(result) is int
    assert result == 7
    assert result == 8
