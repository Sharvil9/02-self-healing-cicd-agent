"""Screen a pinned local artifact on approved frozen repair inputs."""

import argparse
import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path

from probe_k2 import interface_checks, verify_k2
from probe_muse import estimate_segments, probe, verify_artifact

from self_healing_ci.evaluation import input_manifest
from self_healing_ci.llama_model import K2_MODEL, MUSE_MODEL, LlamaCppBackend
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


def run_cases(
    port, api_key, cases, output, *, model=MUSE_MODEL, effort=None,
    max_tokens=MAX_TOKENS, call_seconds=CALL_SECONDS, case_seconds=CASE_SECONDS,
    check_interface=False,
):
    if check_interface:
        try:
            interface = interface_checks(port, api_key)
        except (OSError, RuntimeError, ValueError) as exc:
            interface = {"error": str(exc)}
        (output / "native-interface.json").write_text(json.dumps(interface, indent=2) + "\n")
    summary = {}
    for name, (fixture, oracle, pilot) in cases.items():
        print(f"running {name}", flush=True)
        backend = LlamaCppBackend(
            port=port, max_tokens=max_tokens, timeout_seconds=call_seconds,
            seed=208, body_edits=bool(pilot and pilot.functions), api_key=api_key,
            model=model, reasoning_effort=effort,
        )
        report = repair_repository(
            fixture, backend, oracle=oracle,
            pilot=replace(pilot, deadline_seconds=case_seconds) if pilot else None,
            image=VALIDATOR_IMAGE, budget=ATTEMPTS,
        )
        if model == K2_MODEL:
            for inference in report["inference"]:
                message = json.loads(inference["raw_response"])["choices"][0]["message"]
                inference["metadata"]["segment_token_estimates"] = estimate_segments(
                    port, api_key, message.get("reasoning_content", ""), message.get("content", ""),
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
            "first_response_verified": verified and report["counters"]["model_calls"] == 1,
            "verified_revision": verified and any(
                item["validation"]["exit_code"] == 1 for item in attempts[:-1]
            ),
            "valid_refusal": refusal,
        }
        print(name, json.dumps(summary[name]), flush=True)
        # Abort the owned runtime after a transport failure or resource-limit verdict.
        if report["outcome"] == "blocked" and (
            model == MUSE_MODEL or not report.get("error", "").startswith((
                "LlamaMalformedResponse:", "LlamaTruncatedResponse:",
            ))
        ):
            break
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, type=Path)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--partition", choices=("core", "development", "held-out", "all"), required=True
    )
    parser.add_argument("--k2-profile", choices=("common", "optimized"))
    parser.add_argument("--k2-context", choices=(4096, 8192, 16384, 32768, 65536), type=int)
    parser.add_argument("--k2-interface", action="store_true")
    parser.add_argument(
        "--case", action="append", help="run a named case from the selected frozen partition"
    )
    args = parser.parse_args()
    partitions = (
        ("development", "held-out", "core") if args.partition == "all" else (args.partition,)
    )
    cases = {
        name: case for partition in partitions for name, case in frozen_cases(partition).items()
    }
    if args.case:
        if set(args.case) - cases.keys():
            parser.error("case is outside the selected frozen partition")
        cases = {name: case for name, case in cases.items() if name in args.case}
    if (args.k2_context or args.k2_interface) and args.k2_profile is None:
        parser.error("K2 options require an explicit --k2-profile")
    model, effort = MUSE_MODEL, None
    context, gpu = CONTEXT, "26"
    reasoning_budget = None
    max_tokens, call_seconds, case_seconds = MAX_TOKENS, CALL_SECONDS, CASE_SECONDS
    if args.k2_profile:
        model, effort = K2_MODEL, "low"
        context, gpu = args.k2_context or CONTEXT, "all"
        call_seconds, case_seconds = 240, 810
        if args.k2_profile == "optimized":
            if context < 16384:
                parser.error("optimized K2 requires a measured context of at least 16K")
            effort = "high"
            reasoning_budget = 1024
            max_tokens, call_seconds, case_seconds = min(32768, context - 4096), 360, 1020
    controller = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                         text=True, timeout=5).strip()
    implementation = sorted((ROOT / "src/self_healing_ci").glob("*.py"))
    implementation.extend(
        Path(__file__).with_name(name)
        for name in ("run_muse_repair.py", "probe_muse.py", "probe_k2.py")
    )
    source_hashes = hashes({
        path.resolve().relative_to(ROOT).as_posix(): path.read_bytes() for path in implementation
    })
    args.output.mkdir(exist_ok=False)
    server, artifact = args.server.absolute(), args.artifact.resolve(strict=True)
    metadata = verify_k2(server, artifact) if args.k2_profile else verify_artifact(server, artifact)
    result = probe(
        server, artifact, context, gpu, 512 if args.k2_profile else 128, model=model,
        reasoning_budget=reasoning_budget,
        repairs=lambda port, api_key: run_cases(
            port, api_key, cases, args.output, model=model, effort=effort, max_tokens=max_tokens,
            call_seconds=call_seconds, case_seconds=case_seconds,
            check_interface=args.k2_interface,
        ),
    )
    summary = {
        "artifact": metadata, "controller_head": controller, "partition": args.partition,
        "controller_source_sha256": source_hashes,
        "pilot_input_digest": PILOT_DIGEST if args.partition != "core" else None,
        "validator_image": VALIDATOR_IMAGE,
        "budget": {
            "context": context, "generation_tokens": max_tokens, "reasoning_effort": effort,
            "model_call_seconds": call_seconds, "pilot_case_seconds": case_seconds,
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
