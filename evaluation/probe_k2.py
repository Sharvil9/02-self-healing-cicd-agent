"""Run progressive native probes against the pinned local IFM K2 checkpoint."""

import argparse
import hashlib
import http.client
import json
import subprocess
import time
from pathlib import Path

from probe_muse import probe, request

MODEL = "k2-horizon-7b-q8-0"
SHA256 = "5a98a289aba5c8c99ef05c9261287f19e8f586fd679bab45b632eb86b47809bf"
REVISION = "d263b697e5b882110bba9f7213107e8c2368ef34"
CONTEXTS = (4096, 8192, 16384, 32768, 65536, 131072)


def interface_checks(port, api_key):
    messages = [{"role": "user", "content": "Request the synthetic shipping rate for harbor."}]
    markers = {
        "low": "<ifm|think_faster>", "medium": "<ifm|think_fast>", "high": "<ifm|think>",
    }
    templates = {}
    for effort, marker in markers.items():
        status, result = request(port, "POST", "/apply-template", {
            "messages": messages, "chat_template_kwargs": {"reasoning_effort": effort},
        }, api_key=api_key)
        templates[effort] = {"status": status, "marker": marker,
                             "observed": result.get("prompt", "").rstrip().endswith(marker)}
    tool = {
        "type": "function",
        "function": {
            "name": "read_demo_rate",
            "description": "Look up a shipping rate in the synthetic exercise.",
            "parameters": {"type": "object", "properties": {"zone": {"type": "string"}},
                           "required": ["zone"], "additionalProperties": False},
        },
    }
    response_code, response = request(port, "POST", "/v1/chat/completions", {
        "model": MODEL, "messages": messages, "tools": [tool], "tool_choice": "required",
        "max_tokens": 384, "temperature": 0, "chat_template_kwargs": {"reasoning_effort": "low"},
    }, api_key=api_key, timeout=85)
    choices = response.get("choices") or [{}]
    tool_calls = choices[0].get("message", {}).get("tool_calls", [])
    return {"template_efforts": templates, "tool_probe_status": response_code,
            "tool_calls": tool_calls, "tool_response": response,
            "cancellation": cancel_stream(port, api_key)}


def cancel_stream(port, api_key):
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "user", "content": "List 150 distinct examples of packing supplies."}
        ],
        "max_tokens": 768, "stream": True, "temperature": 0,
        "chat_template_kwargs": {"reasoning_effort": "low"},
    }
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    busy = False
    saw_delta = False
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(payload), headers)
        response = conn.getresponse()
        for _ in range(20):
            line = response.readline(8192)
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            delta = json.loads(line[6:])["choices"][0].get("delta", {})
            if delta.get("content") or delta.get("reasoning_content"):
                saw_delta = True
                status, slots = request(port, "GET", "/slots", api_key=api_key)
                busy = status == 200 and any(slot.get("is_processing") for slot in slots)
                break
        response.close()
    finally:
        conn.close()
    started = time.monotonic()
    while time.monotonic() - started < 8:
        status, slots = request(port, "GET", "/slots", api_key=api_key)
        if status == 200 and slots and not any(slot.get("is_processing") for slot in slots):
            return {"observed_generation": saw_delta, "busy_before_disconnect": busy,
                    "idle_after_disconnect": True, "release_seconds": time.monotonic() - started}
        time.sleep(0.2)
    return {"observed_generation": saw_delta, "busy_before_disconnect": busy,
            "idle_after_disconnect": False}


def verify_k2(server: Path, artifact: Path):
    version = subprocess.check_output(
        [str(server), "--version"], stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        env={}, timeout=20, text=True,
    ).strip()
    with artifact.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    size = artifact.stat().st_size
    if digest != SHA256 or size != 9_573_964_160:
        raise ValueError("K2 GGUF does not match the pinned IFM release")
    return {
        "model": MODEL, "artifact": str(artifact), "artifact_bytes": size,
        "sha256": digest, "runtime": version, "runtime_path": str(server),
        "artifact_revision": REVISION,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--min-context", type=int, choices=CONTEXTS, default=4096)
    parser.add_argument("--max-context", type=int, choices=CONTEXTS, default=32768)
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="low")
    parser.add_argument("--cache-type", choices=("f16", "q8_0"), default="f16")
    parser.add_argument("--reasoning-budget", type=int, choices=(64, 128, 256))
    parser.add_argument("--microbatch", type=int, choices=(64, 128, 256, 512), default=64)
    parser.add_argument("--smoke-only", action="store_true")
    args = parser.parse_args()
    server, artifact = args.server.absolute(), args.artifact.resolve(strict=True)
    with args.output.open("x", encoding="utf-8") as stream:
        def record(value):
            stream.write(json.dumps(value) + "\n")
            stream.flush()

        record({
            **verify_k2(server, artifact),
            "effort": args.effort, "temperature": 1, "top_p": 0.95, "top_k": 64, "seed": 208,
        })
        for context in CONTEXTS:
            if not args.min_context <= context <= args.max_context:
                continue
            result = probe(
                server, artifact, context, "all", 512, smoke_only=args.smoke_only,
                model=MODEL, effort=args.effort, max_tokens=1024, request_seconds=780,
                cache_type=args.cache_type, reasoning_budget=args.reasoning_budget,
                microbatch=args.microbatch,
            )
            record(result)
            completion = result.get("completion", {})
            print(context, result.get("error"), completion.get("correct"), flush=True)
            if "error" in result or not completion.get("correct"):
                return 2
            if args.smoke_only:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
