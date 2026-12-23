"""Rehearsal only. The loopback adapter is not a TensorZero gateway."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import current_parity as parity
import tomllib
from current_fixture import LOST, Fixture, cases, config, serve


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


def rehearse():
    with serve(Fixture(("127.0.0.1", 0))) as provider:
        adapter = ThreadingHTTPServer(("127.0.0.1", 0), Adapter)
        adapter.config = tomllib.loads(config())
        adapter.provider = provider
        with serve(adapter) as gateway:
            return parity.probe(gateway, provider)


class CurrentParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = rehearse()

    def test_portable_shape(self):
        doc = tomllib.loads(config())
        self.assertIs(doc["gateway"]["observability"]["enabled"], False)
        expected = {
            "mechanical": 2,
            "mechanical-batch": 2,
            "integration": 2,
            "bigread": 2,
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

    def test_all_41_cases_over_http(self):
        parity.validate(self.receipt)
        counts = Counter(row["result"] for row in self.receipt["checks"])
        self.assertEqual(len(set(cases())), 41)
        self.assertEqual(
            counts, {"success": 17, "exhausted": 8, "client_closed_after_first_token": 8, "unknown_effect": 8}
        )
        # Winning slots sum to 28 requests, exhaustion to 17, loss to 15, cancellation to 8.
        self.assertEqual(self.receipt["provider_requests"], 68)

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

    def test_comparison_rejects_failed_cleanup_and_detects_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            for i, d in enumerate((left, right)):
                d.mkdir()
                (d / "current.json").write_text(json.dumps(self.receipt))
                (d / "tensorzero.toml").write_text(config())
                (d / "images.json").write_text(
                    json.dumps(
                        {
                            "gateway": {
                                "id": f"sha256:{i:064x}",
                                "ref": f"sha256:{i:064x}",
                                "arch": "arm64",
                                "os": "linux",
                            },
                            "provider": {
                                "id": "sha256:" + "2" * 64,
                                "arch": "arm64",
                                "os": "linux",
                                "ref": json.loads((parity.HERE / "baseline.json").read_text())[
                                    "synthetic_provider_image"
                                ],
                            },
                        }
                    )
                )
                (d / "cleanup.json").write_text(json.dumps({"test_exit_status": 0, "cleanup_complete": True}))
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
