"""Isolated synthetic routing profiles for the optional TensorZero suite."""

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Keep the original matrix fixed. Apply reviewed routing changes only to current.
HISTORICAL_WIDTHS = {
    "mechanical": 2,
    "mechanical-batch": 2,
    "integration": 2,
    "bigread": 2,
    "judgment": 3,
    "deep": 3,
    "classifier": 2,
    "compression": 1,
}
PROFILES = {
    "current": {**HISTORICAL_WIDTHS, "bigread": 1},
    "historical": HISTORICAL_WIDTHS,
}
USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
LOST = "response_lost_after_accept"
CANCEL = "cancel_after_first_token"


def cases(profile="current"):
    for name, count in PROFILES[profile].items():
        for i in range(1, count + 1):
            yield name, f"first_success_{i}"
        for scenario in ("all_fail", LOST, CANCEL):
            yield name, scenario


def model(name, slot):
    return f"{name}-slot-{slot}"


def config(profile="current"):
    lines = ["[gateway]", 'bind_address = "0.0.0.0:3000"', "[gateway.observability]", "enabled = false"]
    for name, width in PROFILES[profile].items():
        slots = [f"p{i}" for i in range(1, width + 1)]
        lines += [f'[models."tier-{name}"]', f"routing = {json.dumps(slots)}"]
        for i, slot in enumerate(slots, 1):
            lines += [
                f'[models."tier-{name}".providers.{slot}]',
                'type = "openai"',
                f'model_name = "{model(name, i)}"',
                'api_base = "http://provider:8080/v1/"',
                'api_key_location = "none"',
            ]
        lines += [
            f'[functions."{name}"]',
            'type = "chat"',
            f'[functions."{name}".variants.default]',
            'type = "chat_completion"',
            f'model = "tier-{name}"',
        ]
    return "\n".join(lines) + "\n"


@contextmanager
def serve(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            worker.join()


class Fixture(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, profile="current"):
        super().__init__(address, Handler)
        self.profile = profile
        self.lock = threading.Lock()
        self.events = []
        self.invalid = 0
        self.released = {name: threading.Event() for name in PROFILES[profile]}


def decode(body, profile):
    # TensorZero can encode the user message as a string or a list of text parts.
    content = body["messages"][-1]["content"]
    if isinstance(content, list) and len(content) == 1:
        content = content[0]["text"]
    name, action = content.split(":")
    if (name, action) not in cases(profile):
        raise ValueError("unknown case")
    slots = [model(name, i) for i in range(1, PROFILES[profile][name] + 1)]
    slot = slots.index(body["model"]) + 1
    if body.get("stream", False) is not (action == CANCEL):
        raise ValueError("unexpected stream mode")
    return name, action, slot


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, data):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/trace":
            with self.server.lock:
                snapshot = {
                    "profile": self.server.profile,
                    "invalid": self.server.invalid,
                    "events": [dict(x) for x in self.server.events],
                }
            self.reply(200, snapshot)
        elif self.path == "/health":
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {})

    def do_POST(self):
        self.connection.settimeout(8)
        if self.path.startswith("/client-closed/"):
            name = self.path.removeprefix("/client-closed/")
            signal = self.server.released.get(name)
            with self.server.lock:
                last = self.server.events[-1] if self.server.events else {}
                valid = (
                    signal is not None
                    and not signal.is_set()
                    and last.get("case") == f"{name}:{CANCEL}"
                    and last["outcome"] == "running"
                )
                if valid:
                    signal.set()
                else:
                    self.server.invalid += 1
            self.reply(200 if valid else 400, {})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.path != "/v1/chat/completions" or not 0 < size <= 131072:
                raise ValueError("invalid request")
            name, action, slot = decode(json.loads(self.rfile.read(size)), self.server.profile)
        except (KeyError, ValueError, IndexError, AttributeError, TypeError, TimeoutError):
            with self.server.lock:
                self.server.invalid += 1
            self.reply(400, {"error": {"message": "invalid synthetic request"}})
            return
        event = {"case": f"{name}:{action}", "slot": slot, "outcome": "running"}
        with self.server.lock:
            self.server.events.append(event)
        outcome = "fixture_error"
        try:
            outcome = self.simulate(name, action, slot)
        finally:
            with self.server.lock:
                event["outcome"] = outcome

    def simulate(self, name, action, slot):
        if action == "all_fail" or (action.startswith("first_success_") and slot < int(action.rsplit("_", 1)[1])):
            self.reply(503, {"error": {"message": "synthetic unavailable", "type": "server_error"}})
            return "unavailable"
        if action == LOST and slot == 1:
            # Simulated acceptance followed by EOF, before sending an HTTP status.
            self.close_connection = True
            return "accepted_without_reply"
        ident = model(name, slot)
        base = {"id": "chatcmpl-synthetic", "created": 1, "model": ident}
        message = {"role": "assistant", "content": ident}
        if action != CANCEL:
            self.reply(
                200,
                {
                    **base,
                    "object": "chat.completion",
                    "usage": USAGE,
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                },
            )
            return "ok"

        # Keep bytes outstanding after the first token. A write error is evidence of a
        # closed transport. A clean write proves nothing about a remote cancellation.
        def chunk(delta, finish=None):
            data = {
                **base,
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            return f"data: {json.dumps(data)}\n\n".encode()

        frames = [chunk(message)] + [chunk({"content": "."})] * 8 + [chunk({}, "stop"), b"data: [DONE]\n\n"]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(sum(map(len, frames))))
        self.end_headers()
        try:
            for i, frame in enumerate(frames):
                self.wfile.write(frame)
                self.wfile.flush()
                # The probe must receive the first content and close before any
                # subsequent content is sent. Buffered-to-completion streams fail.
                if i == 0 and not self.server.released[name].wait(5):
                    return "missing_client_close"
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError):
            return "peer_closed"
        return "all_frames_written"
