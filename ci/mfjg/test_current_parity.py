"""Rehearsal only. The loopback adapter is not a TensorZero gateway."""

import copy
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import current_parity as parity
import tomllib
from current_fixture import CANCEL, LOST, Fixture, cases, config, serve


class Adapter(BaseHTTPRequestHandler):
    """Route by the generated TOML, with no knowledge of the case markers."""

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def do_POST(self):
        if self.path != "/openai/v1/chat/completions":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = body["model"].removeprefix("tensorzero::function_name::")
        fn = self.server.config["functions"][name]["variants"]["default"]
        route = self.server.config["models"][fn["model"]]
        for alias in route["routing"]:
            body["model"] = route["providers"][alias]["model_name"]
            conn = HTTPConnection(*self.server.provider, timeout=3)
            try:
                conn.request("POST", "/v1/chat/completions", json.dumps(body))
                try:
                    response = conn.getresponse()
                except RemoteDisconnected:
                    continue
                with response:
                    if response.status != 200:
                        response.read()
                        continue
                    self.send_response(200)
                    self.send_header("Content-Type", response.getheader("Content-Type"))
                    self.end_headers()
                    try:
                        for line in response:
                            self.wfile.write(line)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
            finally:
                conn.close()
        self.send_error(502, "no healthy provider")


def rehearse(profile="current"):
    with serve(Fixture(("127.0.0.1", 0), profile)) as provider:
        adapter = ThreadingHTTPServer(("127.0.0.1", 0), Adapter)
        adapter.config = tomllib.loads(config(profile))
        adapter.provider = provider
        with serve(adapter) as gateway:
            return parity.probe(gateway, provider, profile=profile)


def write_run(directory, receipt, image_number):
    directory.mkdir()
    for filename in ("current_fixture.py", "current_parity.py"):
        shutil.copyfile(parity.HERE / filename, directory / filename)
    (directory / "current.json").write_text(json.dumps(receipt))
    (directory / "tensorzero.toml").write_text(config(receipt["profile"]))
    gateway_id = f"sha256:{image_number:064x}"
    images = {
        "gateway": {"id": gateway_id, "ref": gateway_id, "arch": "arm64", "os": "linux"},
        "provider": {
            "id": "sha256:" + "2" * 64,
            "arch": "arm64",
            "os": "linux",
            "ref": json.loads((parity.HERE / "baseline.json").read_text())["synthetic_provider_image"],
        },
    }
    (directory / "images.json").write_text(json.dumps(images))
    cleanup = {
        "test_exit_status": 0,
        "cleanup_complete": True,
        "network_id": f"{image_number + 10:064x}",
        "container_ids": [f"{image_number * 3 + slot:064x}" for slot in (1, 2, 3)],
    }
    (directory / "cleanup.json").write_text(json.dumps(cleanup))


class FirstTokenTest(unittest.TestCase):
    choice = {"index": 0, "delta": {"content": "bigread-slot-1"}}

    class Stream(io.BytesIO):
        def getheader(self, name, default):
            return "text/event-stream; charset=utf-8" if name == "Content-Type" else default

    @staticmethod
    def event(**chunk):
        return b"data: " + json.dumps(chunk).encode() + b"\n\n"

    def test_rejects_non_sse_media_type(self):
        response = self.Stream(self.event(choices=[self.choice]))
        with (
            patch.object(response, "getheader", return_value="text/event-stream-invalid"),
            self.assertRaises(ValueError),
        ):
            parity.first_token(response)

    def test_stops_at_first_complete_content_event(self):
        prelude = self.event(choices=[{"index": 0, "delta": {"role": "assistant", "content": None}}])
        token = self.event(choices=[self.choice])
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                raw = (b": ping\n\n" + prelude + token).replace(b"\n", newline)
                response = self.Stream(raw + b"unread")
                self.assertEqual(parity.first_token(response), "bigread-slot-1")
                self.assertEqual(response.read(), b"unread")

    def test_rejects_errors_incomplete_events_and_conflicting_choices(self):
        token = self.event(choices=[self.choice])
        error = {"message": "interrupted"}
        cases = {
            "earlier error": self.event(error=error) + token,
            "mixed error": self.event(error=error, choices=[self.choice]),
            "error field": b"event: error\n" + token,
            "missing separator": token[:-1],
            "truncated line": token[:-2],
            "missing choices": self.event() + token,
            "conflicting choice": self.event(choices=[self.choice, {"index": 1, "finish_reason": "stop"}]),
            "other index": self.event(choices=[dict(self.choice, index=1)]),
            "boolean index": self.event(choices=[dict(self.choice, index=False)]),
            "early finish": self.event(choices=[dict(self.choice, finish_reason="stop")]),
            "non-text content": self.event(choices=[{"index": 0, "delta": {"content": False}}]) + token,
            "early done": b"data: [DONE]\n\n" + token,
        }
        for name, raw in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                parity.first_token(self.Stream(raw))


class CurrentParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = rehearse()
        cls.historical = rehearse("historical")

    def test_portable_shape(self):
        doc = tomllib.loads(config())
        self.assertIs(doc["gateway"]["observability"]["enabled"], False)
        expected = {
            "mechanical": 2,
            "mechanical-batch": 2,
            "integration": 2,
            "bigread": 1,
            "judgment": 3,
            "deep": 3,
            "classifier": 2,
            "compression": 1,
        }
        self.assertEqual(doc["functions"].keys(), expected.keys())
        for name, count in expected.items():
            route = doc["models"]["tier-" + name]
            self.assertEqual(len(route["routing"]), count)
            self.assertEqual(set(route["routing"]), set(route["providers"]))
            for provider in route["providers"].values():
                self.assertEqual(provider["api_base"], "http://provider:8080/v1/")
                self.assertEqual(provider["api_key_location"], "none")

    def test_all_40_cases_over_http(self):
        parity.validate(self.receipt)
        counts = Counter(row["result"] for row in self.receipt["checks"])
        self.assertEqual(len(set(cases())), 40)
        self.assertEqual(
            counts, {"success": 16, "exhausted": 8, "client_closed_after_first_token": 8, "unknown_effect": 8}
        )
        # Winning slots sum to 26 requests, exhaustion to 16, loss to 14, cancellation to 8.
        self.assertEqual(self.receipt["provider_requests"], 64)

    def test_historical_profile_retains_41_cases(self):
        parity.validate(self.historical, "historical")
        self.assertNotEqual(self.historical["suite_sha256"], self.receipt["suite_sha256"])
        self.assertEqual(set(cases("historical")), set(cases()) | {("bigread", "first_success_2")})
        counts = Counter(row["result"] for row in self.historical["checks"])
        self.assertEqual(
            counts, {"success": 17, "exhausted": 8, "client_closed_after_first_token": 8, "unknown_effect": 8}
        )
        self.assertEqual(self.historical["provider_requests"], 68)
        rows = {r["case"]: r for r in self.historical["checks"]}
        self.assertEqual(rows["bigread:first_success_2"]["token"], "bigread-slot-2")
        self.assertEqual(rows["bigread:" + LOST]["result"], "unknown_effect")
        self.assertEqual(rows["bigread:" + LOST]["status"], 200)

    def test_bigread_stops_after_a_single_ambiguous_reply(self):
        rows = {row["case"]: row for row in self.receipt["checks"]}
        self.assertNotIn("bigread:first_success_2", rows)
        row = rows["bigread:" + LOST]
        self.assertEqual(row["status"], 502)
        self.assertEqual(row["result"], "unknown_effect")
        self.assertEqual([x["outcome"] for x in row["events"]], ["accepted_without_reply"])

    def test_select_historical_configuration(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(parity.HERE / "current_parity.py"), "--profile", "historical", "--config"],
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = tomllib.loads(proc.stdout)
        self.assertEqual(doc["models"]["tier-bigread"]["routing"], ["p1", "p2"])

    def test_reject_receipt_with_incorrect_or_missing_profile(self):
        with self.assertRaises(ValueError):
            parity.validate({**self.receipt, "profile": "historical"})
        with self.assertRaisesRegex(ValueError, "incompatible harness"):
            parity.validate({**self.receipt, "profile": "historical"}, "historical")
        altered = self.receipt.copy()
        altered.pop("profile", None)
        with self.assertRaises(ValueError):
            parity.validate(altered)

    def test_mismatched_provider_stops_before_first_request(self):
        with serve(Fixture(("127.0.0.1", 0), "historical")) as address:
            with self.assertRaisesRegex(ValueError, "provider profile mismatch"):
                parity.probe(address, address)
            self.assertEqual(parity.trace(address, "historical"), [])

    def test_rehearsal_rejects_bad_usage(self):
        for total in (4, 5.0):
            usage = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": total}
            with self.subTest(total=total), patch("current_fixture.USAGE", usage):
                with self.assertRaisesRegex(ValueError, "usage mismatch"):
                    rehearse()

    def test_retry_observed_only_in_final_snapshot_fails(self):
        last = self.receipt["checks"][-1]["events"][-1]
        actual_trace = parity.trace
        final_case_seen = False

        def trace(provider, profile):
            nonlocal final_case_seen
            events = actual_trace(provider, profile)
            if final_case_seen:
                return events + [last]
            if events and events[-1]["case"] == last["case"] and events[-1]["outcome"] != "running":
                final_case_seen = True
            return events

        with patch("current_parity.trace", trace):
            with self.assertRaisesRegex(ValueError, "late provider traffic"):
                rehearse()

    def test_rehearsal_and_wrapper_require_known_profile(self):
        for command in (
            [sys.executable, "-B", str(parity.HERE / "rehearse_current.py"), "output.json"],
            ["bash", str(parity.HERE / "qualify-current.sh")],
        ):
            with self.subTest(command=command):
                proc = subprocess.run([*command, "--profile", "unknown"], text=True, capture_output=True)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("historical", proc.stderr)

    def test_recovered_fallback_stays_unknown(self):
        row = next(r for r in self.receipt["checks"] if r["case"] == "deep:" + LOST)
        self.assertEqual(row["status"], 200)
        self.assertEqual(row["result"], "unknown_effect")
        self.assertEqual([x["outcome"] for x in row["events"]], ["accepted_without_reply", "ok"])

    def test_lost_reply_recovery_is_bound_to_route_width(self):
        altered = copy.deepcopy(self.receipt)
        case = "bigread:" + LOST
        row = next(r for r in altered["checks"] if r["case"] == case)
        row.update(next(r for r in self.historical["checks"] if r["case"] == case))
        altered["provider_requests"] += 1
        with self.assertRaisesRegex(ValueError, "invalid recovery"):
            parity.validate(altered)

    def test_reject_incomplete_or_mixed_receipt(self):
        for attack in (
            lambda d: d["checks"].pop(),
            lambda d: d["checks"].reverse(),
            lambda d: d.update(suite_sha256="changed"),
            lambda d: d.update(provider_requests=0),
            lambda d: d.update(provider_requests=float(d["provider_requests"])),
            lambda d: d["checks"][0].update(token="another-winner"),
            lambda d: d["checks"][0]["events"][0].update(case="foreign"),
            lambda d: d["checks"][1]["events"][1].update(slot=1),
            lambda d: d["checks"][2]["events"].pop(),
            lambda d: d["checks"][3].update(result="success"),
            lambda d: d["checks"][4]["events"][0].update(outcome="ok"),
        ):
            altered = copy.deepcopy(self.receipt)
            attack(altered)
            with self.assertRaises(ValueError):
                parity.validate(altered)

    def test_invalid_attempts_fail_even_with_matching_totals(self):
        for receipt in self.receipt, self.historical:
            for case, mutate in (
                ("mechanical:first_success_2", lambda events: events.reverse()),
                ("mechanical:" + LOST, lambda events: events.append(events[0])),
                ("mechanical:" + CANCEL, lambda events: events.clear()),
            ):
                with self.subTest(profile=receipt["profile"], case=case):
                    altered = copy.deepcopy(receipt)
                    row = next(row for row in altered["checks"] if row["case"] == case)
                    mutate(row["events"])
                    altered["provider_requests"] = sum(len(row["events"]) for row in altered["checks"])
                    with self.assertRaises(ValueError):
                        parity.validate(altered, receipt["profile"])

    def test_comparison_rejects_mixed_profiles_and_mismatched_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            write_run(left, self.receipt, 0)
            write_run(right, self.historical, 1)
            for profile in "current", "historical":
                with self.assertRaisesRegex(ValueError, "profile mismatch"):
                    parity.compare(left, right, profile)
            (left / "current.json").write_text(json.dumps(self.historical))
            with self.assertRaisesRegex(ValueError, "config mismatch"):
                parity.compare(left, right, "historical")
            (left / "tensorzero.toml").write_text(config("historical"))
            result = parity.compare(left, right, "historical")
            self.assertEqual((result["profile"], result["checks"], result["equal"]), ("historical", 41, True))

    def test_comparison_rejects_failed_cleanup_and_detects_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            write_run(left, self.receipt, 0)
            write_run(right, self.receipt, 1)
            self.assertTrue(parity.compare(left, right)["equal"])
            changed = copy.deepcopy(self.receipt)
            changed["checks"][2]["status"] = 503
            (right / "current.json").write_text(json.dumps(changed))
            self.assertEqual(parity.compare(left, right)["differences"], ["mechanical:all_fail"])
            (right / "images.json").write_bytes((left / "images.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "distinct images"):
                parity.compare(left, right)
            (right / "cleanup.json").write_text(json.dumps({"test_exit_status": 0, "cleanup_complete": False}))
            with self.assertRaisesRegex(ValueError, "cleanup"):
                parity.compare(left, right)

    def test_comparison_requires_unambiguous_profile_and_complete_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            write_run(left, self.receipt, 0)
            write_run(right, self.receipt, 1)
            cleanup = right / "cleanup.json"
            original = json.loads(cleanup.read_text())
            for change in ({"test_exit_status": False}, {"network_id": ""}, {"container_ids": ["0" * 64] * 3}):
                with self.subTest(change=change):
                    cleanup.write_text(json.dumps({**original, **change}))
                    with self.assertRaisesRegex(ValueError, "cleanup"):
                        parity.compare(left, right)
            cleanup.write_text(json.dumps(original))
            receipt = right / "current.json"
            receipt.write_text('{"profile":"historical",' + receipt.read_text()[1:])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                parity.compare(left, right)

    def test_comparison_requires_matching_image_platforms_and_staged_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            write_run(left, self.receipt, 0)
            write_run(right, self.receipt, 1)
            originals = {path: path.read_text() for path in (left / "images.json", right / "images.json")}
            for kind in ("gateway", "provider"):
                for arch in (True, "", " ", "amd64"):
                    with self.subTest(kind=kind, arch=arch):
                        for path, original in originals.items():
                            images = json.loads(original)
                            images[kind]["arch"] = arch
                            path.write_text(json.dumps(images))
                        with self.assertRaisesRegex(ValueError, "platform"):
                            parity.compare(left, right)
            for path, original in originals.items():
                path.write_text(original)
            for filename in ("current_fixture.py", "current_parity.py"):
                with self.subTest(filename=filename):
                    path = right / filename
                    path.write_text("# changed\n")
                    with self.assertRaisesRegex(ValueError, "source mismatch"):
                        parity.compare(left, right)
                    shutil.copyfile(parity.HERE / filename, path)

    def test_wrapper_stages_readable_inputs_propagates_profile_and_cleans_up(self):
        # A private PATH ensures that only this recorder can handle Docker commands.
        docker = """#!/usr/bin/env bash
echo "$*" >> commands
case "$1 $2" in
  "image inspect")
    if [[ $3 == python@* ]]; then printf 'sha256:%064d arm64 linux\\n' 2; else echo "$3 arm64 linux"; fi ;;
  "version --format") echo synthetic ;;
  "network create") printf '%064d\\n' 4 ;;
  "create --pull=never")
    case "$*" in
      *--probe) printf '%064d\\n' 1 ;;
      *--provider) printf '%064d\\n' 3 ;;
      *--config-file*) printf '%064d\\n' 2 ;;
      *) exit 1 ;;
    esac ;;
  "start --attach") cat probe.json ;;
  "inspect "*) echo 0 ;;
  "rm -f") [[ ! -f fail-rm || $3 != *2 ]] ;;
  "start "*|"logs "*|"network rm") ;;
  *) exit 1 ;;
esac
"""
        for receipt, fail in ((self.receipt, False), (self.historical, False), (self.historical, True)):
            profile = receipt["profile"]
            with self.subTest(profile=profile, fail=fail), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for tool in ("bash", "cat", "chmod", "cp", "dirname", "mkdir"):
                    (root / tool).symlink_to(shutil.which(tool))
                (root / "python3").symlink_to(sys.executable)
                (root / "docker").write_text(docker)
                (root / "docker").chmod(0o700)
                (root / "probe.json").write_text(json.dumps(receipt))
                if fail:
                    (root / "fail-rm").touch()
                args = [] if profile == "current" else ["--profile", profile]
                out = root / "receipt"
                proc = subprocess.run(
                    ["bash", str(parity.HERE / "qualify-current.sh"), *args, "sha256:" + "9" * 64, "receipt"],
                    env={"PATH": tmp},
                    cwd=tmp,
                    umask=0o077,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, int(fail), proc.stderr)
                commands = (root / "commands").read_text()
                for mode in ("provider", "probe"):
                    self.assertIn(f"--profile {profile} --{mode}", commands)
                self.assertEqual(out.stat().st_mode & 0o777, 0o700)
                self.assertEqual((out / "tensorzero.toml").read_text(), config(profile))
                cleanup = json.loads((out / "cleanup.json").read_text())
                self.assertEqual(cleanup["test_exit_status"], 0)
                self.assertIs(cleanup["cleanup_complete"], not fail)
                if fail:
                    with self.assertRaisesRegex(ValueError, "cleanup"):
                        parity.load(out, profile)
                else:
                    self.assertEqual(parity.load(out, profile)[0], receipt)
                for i in range(1, 4):
                    self.assertIn(f"rm -f {i:064x}", commands)
                self.assertIn(f"network rm {4:064x}", commands)
                for filename in ("current_parity.py", "current_fixture.py", "tensorzero.toml"):
                    path = out / filename
                    self.assertIn(f"source={path.resolve()},", commands)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o444)


if __name__ == "__main__":
    unittest.main()
