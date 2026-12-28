"""Exercise a synthetic routing profile on one isolated gateway. No provider keys."""

import argparse
import hashlib
import json
import re
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from current_fixture import CANCEL, LOST, PROFILES, USAGE, Fixture, cases, config, model

SCHEMA = "mfjg.current-gateway-probe.v2"
HERE = Path(__file__).resolve().parent
GATEWAY = ("gateway", 3000)
PROVIDER = ("provider", 8080)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse_json(raw):
    def unique_keys(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate JSON field")
        return obj

    return json.loads(raw, object_pairs_hook=unique_keys)


def get(address, path, method="GET"):
    conn = HTTPConnection(*address, timeout=3)
    try:
        conn.request(method, path)
        with conn.getresponse() as response:
            require(response.status == 200, f"{path} returned {response.status}")
            return response.read()
    finally:
        conn.close()


def ready(address):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            get(address, "/health")
            return
        except (HTTPException, OSError, ValueError):
            time.sleep(0.5)
    raise TimeoutError(f"Unavailable synthetic service {address}")


def content_delta(data):
    chunk = parse_json(data)
    require(isinstance(chunk, dict) and "error" not in chunk, "invalid or failed stream event")
    choices = chunk.get("choices")
    require(isinstance(choices, list) and len(choices) == 1, "expected one stream choice")
    choice = choices[0]
    require(isinstance(choice, dict), "invalid stream choice")
    require(type(choice.get("index")) is int and choice["index"] == 0, "unexpected stream index")
    require(choice.get("finish_reason") is None, "stream ended before cancellation")
    delta = choice.get("delta")
    require(isinstance(delta, dict), "invalid stream delta")
    text = delta.get("content")
    require(text is None or isinstance(text, str), "invalid stream content")
    return text


def first_token(response):
    media_type = response.getheader("Content-Type", "").partition(";")[0]
    require(media_type.strip().lower() == "text/event-stream", "expected SSE")
    data = []
    for _ in range(64):
        line = response.readline(65536)
        require(line.endswith(b"\n") and len(line) < 65536, "short or invalid SSE stream")
        line = line[:-1].removesuffix(b"\r")
        if line.startswith(b":"):
            continue
        if line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
            continue
        require(not line, "unexpected SSE field")
        if data:
            # The blank line dispatches the event. Do not read the next one.
            text = content_delta(b"\n".join(data))
            if text:
                return text
            data.clear()
    raise ValueError("stream did not emit content")


def send(address, name, action):
    payload = {
        "model": f"tensorzero::function_name::{name}",
        "messages": [{"role": "user", "content": f"{name}:{action}"}],
        "stream": action == CANCEL,
    }
    conn = HTTPConnection(*address, timeout=15)
    try:
        conn.request("POST", "/openai/v1/chat/completions", json.dumps(payload), {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            if response.status != 200:
                require(400 <= response.status < 600, "unexpected HTTP status")
                response.read(131072)
                return response.status, None
            if action == CANCEL:
                # Leave the response unfinished. The context and finally close both handles.
                return 200, first_token(response)
            reply = parse_json(response.read())
            usage = reply["usage"]
            require(all(type(usage.get(k)) is int and usage[k] == v for k, v in USAGE.items()), "usage mismatch")
            choice = reply["choices"][0]
            require(choice["finish_reason"] == "stop", "unexpected finish reason")
            return 200, choice["message"]["content"]
    finally:
        conn.close()


def trace(provider, profile):
    snapshot = parse_json(get(provider, "/trace"))
    require(snapshot.get("profile") == profile, "provider profile mismatch")
    require(type(snapshot["invalid"]) is int and snapshot["invalid"] == 0, "invalid request reached provider")
    return snapshot["events"]


def wait_events(provider, seen, profile):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        events = trace(provider, profile)[len(seen) :]
        if events and all(x["outcome"] != "running" for x in events):
            return events
        time.sleep(0.02)
    raise TimeoutError("incomplete provider evidence")


def classify(name, action, status, token, events, profile):
    case = f"{name}:{action}"
    require(type(status) is int and (status == 200 or 400 <= status < 600), f"{case} invalid status")
    require(all(e["case"] == case and type(e["slot"]) is int for e in events), f"{case} mixed evidence")
    require([e["slot"] for e in events] == list(range(1, len(events) + 1)), f"{case} invalid order")
    outcomes = [e["outcome"] for e in events]
    if action == CANCEL:
        require(status == 200 and token == model(name, 1), f"{case} missing first token")
        require(outcomes in (["peer_closed"], ["all_frames_written"]), f"{case} unexpected stream trace")
        return "client_closed_after_first_token"
    if action == LOST:
        # Even a successful fallback cannot prove the first request had no effect.
        if status == 200:
            require(PROFILES[profile][name] > 1 and token == model(name, 2), f"{case} invalid recovery")
            require(outcomes == ["accepted_without_reply", "ok"], f"{case} missing lost reply")
        else:
            require(outcomes == ["accepted_without_reply"] and token is None, f"{case} invalid failure")
        return "unknown_effect"
    if action == "all_fail":
        require(status >= 400 and token is None, f"{case} missing terminal error")
        require(outcomes == ["unavailable"] * PROFILES[profile][name], f"{case} incomplete exhaustion")
        return "exhausted"
    winner = int(action.rsplit("_", 1)[1])
    require(status == 200 and token == model(name, winner), f"{case} wrong winner")
    require(outcomes == ["unavailable"] * (winner - 1) + ["ok"], f"{case} wrong fallback sequence")
    return "success"


def digest(profile):
    sources = [
        profile.encode(),
        config(profile).encode(),
        Path(__file__).read_bytes(),
        (HERE / "current_fixture.py").read_bytes(),
    ]
    return hashlib.sha256(b"\0".join(sources)).hexdigest()


def probe(gateway=GATEWAY, provider=PROVIDER, *, profile="current", embedded=False):
    ready(provider)
    if not embedded:
        ready(gateway)
    require(not trace(provider, profile), "provider must start clean")
    seen = []
    rows = []
    for name, action in cases(profile):
        status, token = send(gateway, name, action)
        if action == CANCEL:
            get(provider, "/client-closed/" + name, "POST")
        events = wait_events(provider, seen, profile)
        result = classify(name, action, status, token, events, profile)
        rows.append({"case": f"{name}:{action}", "status": status, "token": token, "events": events, "result": result})
        seen.extend(events)
    require(trace(provider, profile) == seen, "unexpected or late provider traffic")
    return {
        "schema": SCHEMA,
        "profile": profile,
        "suite_sha256": digest(profile),
        "checks": rows,
        "provider_requests": len(seen),
    }


def validate(data, profile="current"):
    require(data.get("profile") == profile, "receipt profile mismatch")
    require(data["schema"] == SCHEMA and data["suite_sha256"] == digest(profile), "incompatible harness")
    total = 0
    for row, (name, action) in zip(data["checks"], cases(profile), strict=True):
        require(row["case"] == f"{name}:{action}", "case order or identity changed")
        result = classify(name, action, row["status"], row["token"], row["events"], profile)
        require(result == row["result"], "trace and verdict disagree")
        total += len(row["events"])
    require(type(data["provider_requests"]) is int and total == data["provider_requests"], "provider count mismatch")


def validate_cleanup(cleanup):
    status = cleanup.get("test_exit_status")
    require(type(status) is int and status == 0 and cleanup.get("cleanup_complete") is True, "run or cleanup failed")
    containers = cleanup.get("container_ids")
    require(isinstance(containers, list) and len(containers) == 3, "incomplete cleanup record")
    ids = [cleanup.get("network_id"), *containers]
    require(
        all(isinstance(i, str) and re.fullmatch("[a-f0-9]{64}", i) for i in ids) and len(set(ids)) == 4,
        "invalid cleanup resource IDs",
    )


def load(directory, profile):
    data = parse_json((directory / "current.json").read_bytes())
    validate(data, profile)
    validate_cleanup(parse_json((directory / "cleanup.json").read_bytes()))
    require((directory / "tensorzero.toml").read_bytes() == config(profile).encode(), "config mismatch")
    for filename in ("current_parity.py", "current_fixture.py"):
        require((directory / filename).read_bytes() == (HERE / filename).read_bytes(), f"{filename} source mismatch")
    images = parse_json((directory / "images.json").read_bytes())
    for kind in ("gateway", "provider"):
        image = images[kind]
        require(re.fullmatch("sha256:[a-f0-9]{64}", image["id"]), f"invalid {kind} ID")
        arch = image.get("arch")
        require(
            image.get("os") == "linux" and isinstance(arch, str) and re.fullmatch("[a-z0-9][a-z0-9_-]*", arch),
            f"invalid {kind} platform",
        )
        ref = image["ref"]
        require(
            ref == image["id"] or re.fullmatch(r"[a-z0-9][a-zA-Z0-9:._/-]*@sha256:[a-f0-9]{64}", ref),
            f"invalid {kind} reference",
        )
    require(images["gateway"]["arch"] == images["provider"]["arch"], "gateway and fixture platform mismatch")
    baseline = json.loads((HERE / "baseline.json").read_text())
    require(images["provider"]["ref"] == baseline["synthetic_provider_image"], "unexpected provider image")
    return data, images


def compare(a, b, profile="current"):
    left, x = load(a, profile)
    right, y = load(b, profile)
    require(x["gateway"]["id"] != y["gateway"]["id"], "comparison needs two distinct images")
    require(x["provider"] == y["provider"], "fixture image mismatch")
    for key in ("arch", "os"):
        require(x["gateway"][key] == y["gateway"][key], f"gateway {key} mismatch")
    diff = [r["case"] for r, s in zip(left["checks"], right["checks"], strict=True) if r != s]
    return {
        "profile": profile,
        "equal": not diff,
        "differences": diff,
        "gateway_ids": [x["gateway"]["id"], y["gateway"]["id"]],
        "checks": len(left["checks"]),
        "unknown_effects_per_run": len(PROFILES[profile]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=PROFILES, default="current")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--config", action="store_true")
    group.add_argument("--provider", action="store_true")
    group.add_argument("--probe", action="store_true")
    group.add_argument("--validate", type=Path)
    group.add_argument("--compare", type=Path, nargs=2, metavar=("LEFT", "RIGHT"))
    args = parser.parse_args()
    if args.config:
        print(config(args.profile), end="")
    elif args.provider:
        with Fixture(("0.0.0.0", 8080), args.profile) as server:
            server.serve_forever()
    elif args.probe:
        print(json.dumps(probe(profile=args.profile), sort_keys=True))
    elif args.validate:
        validate(parse_json(args.validate.read_bytes()), args.profile)
    else:
        report = compare(*args.compare, profile=args.profile)
        print(json.dumps(report, sort_keys=True))
        if not report["equal"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
