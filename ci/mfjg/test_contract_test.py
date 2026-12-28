"""Check synthetic gateway receipts offline, with no gateway or provider process."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import contract_test as gate

ERROR = '{"error":{"message":"No available providers"}}'
ERROR_EVENT = f"data: {ERROR}\n\n"
DONE = "data: [DONE]\n\n"
USAGE = '{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}'
SUCCESS = (
    'data: {"choices":[{"index":0,"delta":{"content":"synthetic-ok"},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
    f'data: {{"choices":[],"usage":{USAGE}}}\n\n' + DONE
)


def run_gate(*, exhausted=(503, ERROR), success=SUCCESS):
    attempts = []

    def send(function, **params):
        if function == "exhausted":
            attempts.extend(["exhausted-fail-0", "exhausted-fail-1"])
            return exhausted if params.get("stream") else (503, ERROR)
        attempts.extend(f"{function}-fail-{i}" for i in range(gate.FUNCTIONS[function] - 1))
        attempts.append(f"{function}-ok")
        if params.get("stream"):
            return 200, success
        if "tools" in params:
            call = {"function": {"name": "lookup", "arguments": '{"path":"README.md"}'}}
            choice = {"message": {"tool_calls": [call]}, "finish_reason": "tool_calls"}
        else:
            content = '{"ok":true}' if "response_format" in params else "synthetic-ok"
            choice = {"message": {"content": content}, "finish_reason": "stop"}
        return 200, json.dumps({"choices": [choice], "usage": json.loads(USAGE)})

    with (
        patch.object(gate, "wait_ready"),
        patch.object(gate, "get", return_value=attempts),
        patch.object(gate, "send", send),
        redirect_stdout(io.StringIO()) as output,
    ):
        gate.run()
    return json.loads(output.getvalue())


class StreamEvidenceTest(unittest.TestCase):
    def test_error_events_invalidate_otherwise_successful_streams(self):
        for stream in (
            ERROR_EVENT + SUCCESS,
            SUCCESS.removesuffix(DONE) + ERROR_EVENT + DONE,
            SUCCESS + ERROR_EVENT.replace("data: ", "data:"),
            SUCCESS.rstrip(),
        ):
            with self.subTest(stream=stream), self.assertRaises(AssertionError):
                run_gate(success=stream)

    def test_gateway_keep_alives_and_optional_data_spacing(self):
        stream = SUCCESS.replace("data: {", ": keep-alive\n\ndata:{").replace("\n", "\r\n")
        self.assertTrue(run_gate(success=stream)["passed"])

    def test_exhaustion_needs_an_http_error_or_complete_error_stream(self):
        for status, raw in (
            (200, ""),
            (200, ": keep-alive\n\n" + DONE),
            (200, ERROR_EVENT),
            (200, ERROR_EVENT + DONE.rstrip()),
            (200, ERROR_EVENT + DONE + ERROR_EVENT),
            (200, ERROR_EVENT + DONE + DONE),
            (200, "data: invalid\n\n" + DONE),
            (200, 'data: {"error":{"message":" "}}\n\n' + DONE),
            (200, 'data: {"error":null}\n\n' + DONE),
            (200, 'data: {"choices":[{"finish_reason":"stop"}]}\n\n' + ERROR_EVENT + DONE),
            (200, 'data: {"error":{"message":"oops"},"choices":[{"finish_reason":"stop"}]}\n\n' + DONE),
            (200, SUCCESS.replace("synthetic-ok", "another result")),
            (204, ERROR_EVENT + DONE),
            (302, ERROR_EVENT + DONE),
        ):
            with self.subTest(status=status, raw=raw), self.assertRaises(AssertionError):
                run_gate(exhausted=(status, raw))

    def test_http_and_sse_errors_preserve_the_18_check_receipt(self):
        error_stream = ": keep-alive\n\n" + ERROR_EVENT.replace("data: ", "data:") + DONE
        for response in ((400, ERROR), (503, ERROR), (200, error_stream.replace("\n", "\r\n"))):
            with self.subTest(response=response):
                receipt = run_gate(exhausted=response)
                self.assertTrue(receipt["passed"])
                self.assertEqual(len(receipt["checks"]), 18)
                self.assertEqual(receipt["checks"][-1], "exhausted:stream:terminal_reason")
                self.assertEqual(receipt["provider_requests"], 54)
