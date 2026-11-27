"""Extract only fixed pytest facts from untrusted job or validator output."""

from __future__ import annotations

import re

_SGR = re.compile(r"\x1b\[[0-9;]{0,24}m")
_STAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{8,24}Z +")
_ENTRY = r"[0-9]{1,5} (?:failed|passed|skipped|xfailed|xpassed|warnings?)"
_SUMMARY = re.compile(rf"({_ENTRY}(?:, {_ENTRY})*) in [0-9]{{1,6}}(?:\.[0-9]{{1,6}})?s")


def _pytest_summary(log: str) -> tuple[dict[str, int], int] | None:
    summaries = []
    failures = 0
    for raw in log.splitlines():
        line = _STAMP.sub("", _SGR.sub("", raw)).strip(" =")
        if line.startswith("FAILED "):
            failures += 1
        if match := _SUMMARY.fullmatch(line):
            entries = [entry.split(" ", 1) for entry in match[1].split(", ")]
            counts = {label: int(count) for count, label in entries}
            if len(counts) != len(entries):
                return None
            summaries.append(counts)
    return (summaries[0], failures) if len(summaries) == 1 else None


def pytest_failure_counts(log: str) -> tuple[int, int] | None:
    """Return failed and passed counts for the supported no-skip profile."""
    result = _pytest_summary(log)
    if result is None:
        return None
    counts, failure_lines = result
    failed = counts.get("failed", 0)
    if {"skipped", "xfailed", "xpassed"} & counts.keys() or not 0 < failed == failure_lines:
        return None
    return failed, counts.get("passed", 0)


def pytest_failure_count(log: str) -> int | None:
    counts = pytest_failure_counts(log)
    return counts[0] if counts is not None else None


def pytest_pass_count(log: str) -> int | None:
    result = _pytest_summary(log)
    if result is None:
        return None
    counts, failure_lines = result
    passed = counts.get("passed", 0)
    if {"failed", "skipped", "xfailed", "xpassed"} & counts.keys() or failure_lines:
        return None
    return passed if passed > 0 else None
