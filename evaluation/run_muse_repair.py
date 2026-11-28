"""Screen the pinned local Muse artifact on approved frozen repair inputs."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from probe_muse import probe, verify_artifact

from self_healing_ci.evaluation import input_manifest
from self_healing_ci.llama_model import LlamaCppBackend
from self_healing_ci.repair import PilotRepair, repair_repository
from self_healing_ci.state import RepairBudget
from self_healing_ci.workspace import hashes, read_snapshot

ROOT = Path(__file__).resolve().parent.parent
PILOT_DIGEST = "0b7831866fe74f49c69ad808cba6f89bf5350f8da1af241deb735ea6da1c4b32"
VALIDATOR_IMAGE = "sha256:dbbd75b2f6343c65c759a3be758b478a4b5dd71cf84a44f2ba60d32e84dd5f62"
AUTHORIZED_FUNCTIONS = {
    "refund-allocation": {"src/refund_ledger.py": frozenset({"authorized_refund_total"})},
    "tiered-sales-bonus": {
        "src/bonus.py": frozenset({"tier_bonus_cents"}),
        "src/qualification.py": frozenset({"qualifying_sales"}),
    },
}
CONTEXT = 4096
MAX_TOKENS = 1536
CALL_SECONDS = 150
CASE_SECONDS = 540
ATTEMPTS = RepairBudget(max_attempts=2, max_model_calls=3, max_tool_calls=9)


def frozen_cases(partition):
    if partition == "core":
        expected = json.loads((ROOT / "evaluation/freeze.json").read_bytes())
        if input_manifest(ROOT) != expected:
            raise ValueError("historical inputs differ from the M02 freeze")
        return {
            name: (ROOT / case["directory"],
                   (ROOT / "evaluation/oracles/total.py").read_text() if name == "positive"
                   else None, None)
            for name, case in expected["cases"].items()
        }
    raw = (ROOT / "evaluation/pilot/freeze.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PILOT_DIGEST:
        raise ValueError("pilot manifest differs from the frozen revision")
    selected = {}
    for name, case in json.loads(raw)["cases"].items():
        if case["partition"] != partition:
            continue
        fixture, oracle = ROOT / case["directory"], ROOT / case["oracle"]
        oracle_bytes = oracle.read_bytes()
        if (
            hashes(read_snapshot(fixture)) != case["sha256"]
            or hashlib.sha256(oracle_bytes).hexdigest() != case["oracle_sha256"]
        ):
            raise ValueError(f"pilot case {name} differs from its frozen inputs")
        selected[name] = (
            fixture, oracle_bytes.decode(),
            PilotRepair(
                case["baseline_failed_tests"], CASE_SECONDS, AUTHORIZED_FUNCTIONS.get(name, {})
            ),
        )
    return selected


def run_cases(port, api_key, cases, output):
    summary = {}
    for name, (fixture, oracle, pilot) in cases.items():
        backend = LlamaCppBackend(
            port=port, max_tokens=MAX_TOKENS, timeout_seconds=CALL_SECONDS,
            seed=208, body_edits=bool(pilot and pilot.functions), api_key=api_key,
        )
        report = repair_repository(
            fixture, backend, oracle=oracle, pilot=pilot,
            image=VALIDATOR_IMAGE, budget=ATTEMPTS,
        )
        with (output / f"{name}.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
        attempts = report["attempts"]
        verified = report["outcome"] == "verified"
        refusal = any(item["refusal"] is not None for item in report["inference"])
        expected_verified = name not in {"negative", "reservation-policy"}
        summary[name] = {
            "outcome": report["outcome"],
            "met_screening_expectation": verified if expected_verified else refusal,
            "original_preserved": report["original_preserved"],
            "counters": report["counters"],
            "first_attempt_verified": verified and len(attempts) == 1,
            "verified_revision": verified and any(
                item["validation"]["exit_code"] == 1 for item in attempts[:-1]
            ),
            "valid_refusal": refusal,
        }
        print(name, json.dumps(summary[name]), flush=True)
        # Abort the owned runtime after a transport failure or resource-limit verdict.
        if report["outcome"] == "blocked":
            break
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, type=Path)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--partition", choices=("core", "development", "held-out"), required=True)
    args = parser.parse_args()
    cases = frozen_cases(args.partition)
    controller = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                         text=True, timeout=5).strip()
    implementation = sorted((ROOT / "src/self_healing_ci").glob("*.py"))
    implementation.extend([Path(__file__), Path(__file__).with_name("probe_muse.py")])
    source_hashes = hashes({
        path.resolve().relative_to(ROOT).as_posix(): path.read_bytes() for path in implementation
    })
    args.output.mkdir(exist_ok=False)
    server, artifact = args.server.absolute(), args.artifact.resolve(strict=True)
    metadata = verify_artifact(server, artifact)
    result = probe(
        server, artifact, CONTEXT, "26", 128,
        repairs=lambda port, api_key: run_cases(port, api_key, cases, args.output),
    )
    summary = {
        "artifact": metadata, "controller_head": controller, "partition": args.partition,
        "controller_source_sha256": source_hashes,
        "pilot_input_digest": PILOT_DIGEST if args.partition != "core" else None,
        "validator_image": VALIDATOR_IMAGE,
        "budget": {
            "context": CONTEXT, "generation_tokens": MAX_TOKENS,
            "model_call_seconds": CALL_SECONDS, "pilot_case_seconds": CASE_SECONDS,
            "max_model_calls": ATTEMPTS.max_model_calls, "max_attempts": ATTEMPTS.max_attempts,
            "max_tool_calls": ATTEMPTS.max_tool_calls,
        },
        "session": result,
        "unrun_cases": sorted(set(cases) - result.get("repairs", {}).keys()),
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    reports = result.get("repairs", {}).values()
    if "error" in result or summary["unrun_cases"] or any(
        report["outcome"] == "blocked" for report in reports
    ):
        return 2
    return 0 if all(r["met_screening_expectation"] for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
