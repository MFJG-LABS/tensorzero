"""Rehearsal only. The loopback adapter is not a TensorZero gateway."""

import copy
import json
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
    (directory / "cleanup.json").write_text(json.dumps({"test_exit_status": 0, "cleanup_complete": True}))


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
        with patch("current_fixture.USAGE", {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 4}):
            with self.assertRaisesRegex(ValueError, "usage mismatch"):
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

    def test_reject_incomplete_or_mixed_receipt(self):
        for attack in (
            lambda d: d["checks"].pop(),
            lambda d: d["checks"].reverse(),
            lambda d: d.update(suite_sha256="changed"),
            lambda d: d.update(provider_requests=0),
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


if __name__ == "__main__":
    unittest.main()
