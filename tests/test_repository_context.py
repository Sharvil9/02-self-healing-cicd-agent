import pytest

from self_healing_ci.repository_context import ContextExcerpt, RepositoryContext


def test_context_reads_only_approved_python_and_keeps_snapshot_copy():
    snapshot = {
        "README.md": b"omit documentation\n",
        ".env": b"omit environment\n",
        "src/../secret.py": b"omit noncanonical path\n",
        "src/.private.py": b"omit hidden file\n",
        "src\\outside.py": b"omit noncanonical path\n",
        "src/quotes/money.py": "# price in €\namount = 2\n".encode(),
        "tests/test_money.py": b"assert amount == 2\n",
    }
    context = RepositoryContext(snapshot)
    snapshot["src/quotes/money.py"] = b"changed after staging\n"

    assert context.list_files() == ("src/quotes/money.py", "tests/test_money.py")
    assert context.read("src/quotes/money.py", 2, 1) == ContextExcerpt(
        "src/quotes/money.py", 2, 2, "amount = 2\n"
    )
    for unsafe in ("README.md", ".env", "src/../secret.py", "/work/src/quotes/money.py"):
        with pytest.raises(ValueError, match="unknown"):
            context.read(unsafe)


def test_source_and_test_selection_from_pytest_node_and_traceback():
    context = RepositoryContext({
        "src/accounting/other.py": b"def subtotal(item):\n    return item\n",
        "src/accounting/quote.py": b"def price(units):\n    return units * 3\n",
        "tests/test_other.py": b"def test_other():\n    assert subtotal(3) == 3\n",
        "tests/test_quote.py": (
            b"from accounting.quote import price\n\n"
            b"def test_quote():\n    assert price(2) == 8\n"
        ),
    })

    test_failure = "FAILED tests/test_quote.py::test_quote - assert 6 == 8"
    source_failure = '  File "/work/src/accounting/quote.py", line 2, in price'
    assert [hit.path for hit in context.select(test_failure, max_files=2)] == [
        "tests/test_quote.py", "src/accounting/quote.py"
    ]
    assert [hit.path for hit in context.select(source_failure, max_files=2)] == [
        "src/accounting/quote.py", "tests/test_quote.py"
    ]


def test_failed_line_is_visible_in_large_file_with_byte_limit():
    path = "src/price.py"
    text = "# € background\n" * 300 + "def price(units):\n    return units * 3\n"
    context = RepositoryContext({path: text.encode()})

    (hit,) = context.select("src/price.py:302: AssertionError", max_bytes=350)
    assert hit.start_line <= 302 <= hit.end_line
    assert "    return units * 3\n" in hit.text
    assert len(hit.path.encode()) + len(hit.text.encode()) <= 350
    assert context.select("src/price.py:9000: AssertionError", max_bytes=1) == ()


def test_search_is_literal_and_result_and_bytes_are_bounded():
    context = RepositoryContext({"src/prices.py": (b"# price.* " + b"x" * 900 + b"\n") * 20})

    hits = context.search("price.*")
    assert 0 < len(hits) <= 12
    assert sum(len(hit.path.encode()) + len(hit.text.encode()) for hit in hits) <= 6_000
    assert all(hit.start_line == hit.end_line for hit in hits)
    assert context.search("price.+") == ()
    with pytest.raises(ValueError, match="one line"):
        context.search("price\n")
    with pytest.raises(ValueError, match="start_line"):
        context.read("src/prices.py", True)


def test_context_rejects_case_collisions_and_noncanonical_text():
    with pytest.raises(ValueError, match="case-colliding"):
        RepositoryContext({"src/Price.py": b"", "src/price.py": b""})
    with pytest.raises(ValueError, match="canonical UTF-8 LF source"):
        RepositoryContext({"src/price.py": b"amount = 2\r\n"})
