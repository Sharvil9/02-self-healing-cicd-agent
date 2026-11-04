# Intentional pytest assertion failure

This independent fixture is deliberately red. The implementation adds one to
the correct sum, while its test expects the mathematical sum.

Run from the repository root:

    uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q

Expected result: exit status 1 with the
test_total_sums_all_values assertion failure. Do not fix this fixture during
M01; it is frozen evaluation input for M02.
