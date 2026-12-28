"""Exercise a disposable gateway using only the synthetic provider network."""

import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from synthetic_provider import FUNCTIONS, USAGE


def get(url):
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def wait_ready(url):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except HTTPError as error:
            error.close()
        except (URLError, TimeoutError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"synthetic service never became ready: {url}")


def send(function, **extra):
    """Send one request; return (status, raw) without raising on gateway errors."""
    body = {
        "model": f"tensorzero::function_name::{function}",
        "messages": [{"role": "user", "content": "synthetic parity check"}],
        **extra,
    }
    try:
        with urlopen(
            Request(
                "http://gateway:3000/openai/v1/chat/completions",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            ),
            timeout=15,
        ) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        raw = error.read().decode(errors="replace")
        error.close()
        return error.code, raw


def attempts_since(before):
    return get("http://provider:8080/attempts")[before:]


def stream_chunks(raw):
    """Read the gateway's data events, ignoring SSE keep-alive comments."""
    events = []
    data = []
    for line in raw.splitlines():
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line:
            if data:
                events.append("\n".join(data))
                data.clear()
        else:
            raise AssertionError("unexpected SSE field")
    if data or len(events) < 2 or events[-1] != "[DONE]":
        raise AssertionError("expected stream evidence followed by a complete [DONE] event")
    try:
        chunks = [json.loads(event) for event in events[:-1]]
    except ValueError as error:
        raise AssertionError("invalid SSE payload before [DONE]") from error
    if not all(isinstance(chunk, dict) for chunk in chunks):
        raise AssertionError("expected JSON objects in stream")
    return chunks


def check_exhausted_stream(status, raw):
    # Before streaming starts, the gateway can return an ordinary HTTP error.
    if 400 <= status < 600:
        return
    if status != 200:
        raise AssertionError(f"unexpected exhausted stream status: {status}")
    for chunk in stream_chunks(raw):
        error = chunk.get("error")
        message = error.get("message") if isinstance(error, dict) else None
        if not isinstance(message, str) or not message.strip() or "choices" in chunk:
            raise AssertionError("expected only OpenAI error events on an exhausted stream")


def request(function, **extra):
    before = len(get("http://provider:8080/attempts"))
    status, raw = send(function, **extra)
    if status != 200:
        raise AssertionError(f"expected 200 for {function}, got {status}: {raw[:200]}")
    expected = [f"{function}-fail-{i}" for i in range(FUNCTIONS[function] - 1)] + [f"{function}-ok"]
    seen = attempts_since(before)
    if seen != expected:
        raise AssertionError(f"fallback evidence mismatch: {function}: {seen!r} != {expected!r}")
    return raw


def run():
    wait_ready("http://provider:8080/health")
    wait_ready("http://gateway:3000/health")
    checks = []
    for function in FUNCTIONS:
        if function == "exhausted":
            continue  # terminal-only route; exercised explicitly below
        plain = json.loads(request(function))
        assert plain["choices"][0]["message"]["content"] == "synthetic-ok", plain
        assert plain["choices"][0]["finish_reason"] == "stop", plain
        assert all(plain["usage"].get(key) == value for key, value in USAGE.items()), plain
        checks.append(f"{function}:chat:fallback:usage")
        raw = request(function, stream=True, stream_options={"include_usage": True})
        chunks = stream_chunks(raw)
        if any("error" in chunk for chunk in chunks):
            raise AssertionError(f"unexpected error in successful stream for {function}")
        text = "".join(
            choice["delta"].get("content", "") or "" for chunk in chunks for choice in chunk.get("choices", [])
        )
        assert text == "synthetic-ok", chunks
        assert any(choice.get("finish_reason") == "stop" for chunk in chunks for choice in chunk.get("choices", [])), (
            chunks
        )
        assert any(
            all((chunk.get("usage") or {}).get(key) == value for key, value in USAGE.items()) for chunk in chunks
        ), chunks
        checks.append(f"{function}:stream:fallback:usage")
    tool = json.loads(
        request(
            "mechanical",
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "lookup",
                        "description": "Synthetic test only",
                        "parameters": {
                            "type": "object",
                            "properties": {"path": {"type": "string"}},
                            "required": ["path"],
                        },
                    },
                }
            ],
            tool_choice="required",
        )
    )
    call = tool["choices"][0]["message"]["tool_calls"][0]
    assert call["function"]["name"] == "lookup", tool
    assert tool["choices"][0]["finish_reason"] == "tool_calls", tool
    assert json.loads(call["function"]["arguments"]) == {"path": "README.md"}, tool
    checks.append("mechanical:tool_call")
    structured = json.loads(request("mechanical", response_format={"type": "json_object"}))
    assert json.loads(structured["choices"][0]["message"]["content"]) == {"ok": True}, structured
    checks.append("mechanical:json")
    # Terminal reasons: a route whose providers all fail must terminate with an
    # error, never succeed, and must have attempted every provider exactly once.
    before = len(get("http://provider:8080/attempts"))
    status, raw = send("exhausted")
    assert 400 <= status < 600, f"exhausted chat did not terminate with an error: {status}"
    seen = attempts_since(before)
    expected = [f"exhausted-fail-{i}" for i in range(FUNCTIONS["exhausted"])]
    assert seen == expected, f"exhausted chat attempts: {seen!r} != {expected!r}"
    checks.append("exhausted:chat:terminal_reason")
    before = len(get("http://provider:8080/attempts"))
    status, raw = send("exhausted", stream=True, stream_options={"include_usage": True})
    check_exhausted_stream(status, raw)
    seen = attempts_since(before)
    assert seen == expected, f"exhausted stream attempts: {seen!r} != {expected!r}"
    checks.append("exhausted:stream:terminal_reason")
    print(
        json.dumps(
            {
                "schema": "mfjg.synthetic-gateway-parity.v1",
                "passed": True,
                "checks": checks,
                "provider_requests": len(get("http://provider:8080/attempts")),
                "cloud_requests": 0,
                "database_migrations": 0,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    run()
