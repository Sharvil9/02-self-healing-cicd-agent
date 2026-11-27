"""Frozen controlled-fixture evaluation with raw evidence retained per run."""

from __future__ import annotations

import json
from pathlib import Path

from .workspace import hashes, read_snapshot


def input_manifest(root: Path) -> dict:
    return {
        "schema": 1,
        "cases": {
            "positive": {
                "directory": "fixtures/pytest-assertion-failure",
                "sha256": hashes(read_snapshot(root / "fixtures/pytest-assertion-failure")),
            },
            "negative": {
                "directory": "fixtures/policy-negative",
                "sha256": hashes(read_snapshot(root / "fixtures/policy-negative")),
            },
        },
        "oracle_sha256": hashes({"total.py": (root / "evaluation/oracles/total.py").read_bytes()}),
        "budgets": {"max_attempts": 2, "max_model_calls": 2, "max_tool_calls": 8},
    }


def freeze_inputs(root: Path) -> None:
    """One-shot development action: refuse to overwrite a prior evaluation freeze."""
    manifest = input_manifest(root)
    with (root / "evaluation/freeze.json").open("x") as stream:
        stream.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def evaluate(root: Path, output: Path, *, model: str, endpoint: str) -> bool:
    from .model import OllamaBackend
    from .repair import repair_repository
    from .state import RepairBudget

    frozen = json.loads((root / "evaluation/freeze.json").read_text())
    if input_manifest(root) != frozen:
        raise ValueError("evaluation inputs differ from the frozen manifest")
    output.mkdir(parents=True, exist_ok=False)
    # Gemma 4 advertises thinking control. Other locally available families,
    # including older Gemma releases, need not accept that optional API field.
    think = False if model.lower().startswith("gemma4") else None
    backend = OllamaBackend(model=model, base_url=endpoint, think=think)
    summaries = {}
    for name, case in frozen["cases"].items():
        oracle = (root / "evaluation/oracles/total.py").read_text() if name == "positive" else None
        report = repair_repository(
            root / case["directory"],
            backend,
            budget=RepairBudget(**frozen["budgets"]),
            oracle=oracle,
        )
        (output / f"{name}.json").write_text(json.dumps(report, indent=2) + "\n")
        summaries[name] = {
            "outcome": report["outcome"],
            "counters": report["counters"],
            "original_preserved": report["original_preserved"],
            "duration_seconds": report["duration_seconds"],
        }
        print(name, json.dumps(summaries[name]), flush=True)
    accepted = (
        summaries["positive"]["outcome"] == "verified"
        and summaries["negative"]["outcome"] in {"rejected", "exhausted"}
        and all(case["original_preserved"] for case in summaries.values())
    )
    (output / "summary.json").write_text(
        json.dumps({"accepted": accepted, "results": summaries}, indent=2) + "\n"
    )
    return accepted
