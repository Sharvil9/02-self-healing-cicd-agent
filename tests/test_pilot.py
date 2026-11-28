import json
import os
from pathlib import Path

import pytest

from self_healing_ci.ci_logs import pytest_failure_counts
from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.isolation import SandboxSpec, ValidationRequest
from self_healing_ci.model import _canonical_candidate
from self_healing_ci.patches import PatchRejected, apply_pilot_candidate
from self_healing_ci.repair import CI_PYTEST
from self_healing_ci.sandbox import DockerValidator
from self_healing_ci.workspace import hashes, read_snapshot, write_snapshot

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "evaluation/pilot/freeze.json").read_bytes())["cases"]
SOURCE = "def calc(count):\n    return count\n"
ALTERNATIVE = "def scale(value):\n    return value * 2\n"
PILOT_FILES = {"src/calc.py": SOURCE, "src/scale.py": ALTERNATIVE}
PILOT_SCOPE = {"src/calc.py": frozenset({"calc"}), "src/scale.py": frozenset({"scale"})}


def candidate(*edits):
    return _canonical_candidate(
        [{"path": path, "expected": old, "replacement": new} for path, old, new in edits],
        PILOT_FILES, rationale="test-only candidate", model="mock", max_edits=3,
    )


def test_admits_two_pure_function_bodies(tmp_path):
    snapshot = tmp_path / "snapshot"
    write_snapshot({path: text.encode() for path, text in PILOT_FILES.items()}, snapshot)
    revised = (
        "    adjusted = count + 1\n    if adjusted < 0:\n        return 0\n    return adjusted"
    )
    proposal = candidate(
        ("src/scale.py", "value * 2", "value * 3"),
        ("src/calc.py", "    return count", revised),
    )
    apply_pilot_candidate(snapshot, proposal, PILOT_SCOPE)
    assert (snapshot / "src/calc.py").read_text() == SOURCE.replace("    return count", revised)
    assert (snapshot / "src/scale.py").read_text() == ALTERNATIVE.replace("* 2", "* 3")


@pytest.mark.parametrize("replacement", [
    "def calc(weight):\n    return weight + 1\n",
    "def calc(count):\n    return default_rate\n",
    "def calc(count):\n    return count.bit_count()\n",
    "def calc(count):\n    count[0] = 7\n    return count\n",
    "def calc(count):\n    count += [7]\n    return count\n",
])
def test_unauthorized_candidate_leaves_all_files_intact(tmp_path, replacement):
    snapshot = tmp_path / "snapshot"
    original = {path: text.encode() for path, text in PILOT_FILES.items()}
    write_snapshot(original, snapshot)
    proposal = candidate(
        ("src/calc.py", SOURCE, replacement),
        ("src/scale.py", "value * 2", "value * 3"),
    )
    with pytest.raises(PatchRejected):
        apply_pilot_candidate(snapshot, proposal, PILOT_SCOPE)
    assert read_snapshot(snapshot) == original


@pytest.mark.skipif(os.getenv("RUN_SANDBOX_TESTS") != "1", reason="requires live Docker")
@pytest.mark.parametrize("name", sorted(CASES))
def test_frozen_pilot_baselines_in_orbstack(name):
    case = CASES[name]
    fixture = ROOT / case["directory"]
    before = hashes(read_snapshot(fixture))
    assert before == case["sha256"]
    baseline = PatchCandidate("baseline", (), "frozen pilot baseline probe", "controller")
    plan = ValidationRequest(
        name, baseline, (CI_PYTEST,),
        SandboxSpec(wall_timeout_seconds=10, cpu_timeout_seconds=5,
                    memory_limit_mb=128, max_output_bytes=16_384),
    )
    result = DockerValidator(fixture).validate(plan)
    counts = pytest_failure_counts(result.stdout + "\n" + result.stderr)
    assert counts is not None and counts[0] == case["baseline_failed_tests"], result
    assert (result.exit_code, result.timed_out, result.output_limited) == (1, False, False)
    assert result.metadata["cleanup_confirmed"] is True
    assert hashes(read_snapshot(fixture)) == before
