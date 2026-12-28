"""Optional loopback probe using the upstream Python package HTTP gateway."""

import argparse
import json
import tempfile
from importlib.metadata import version
from ipaddress import ip_address
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from current_fixture import PROFILES, Fixture, config, serve
from current_parity import probe, require, validate


def run(profile="current"):
    # Restrict this optional developer check to a clean process. Do not reuse
    # operator credentials, proxies or database settings for the local gateway.
    build = version("tensorzero")
    require(build == "2026.6.0", "requires tensorzero==2026.6.0")
    with (
        tempfile.TemporaryDirectory() as d,
        patch.dict("os.environ", HOME=d, TENSORZERO_DISABLE_PSEUDONYMOUS_USAGE_ANALYTICS="1", clear=True),
        serve(Fixture(("127.0.0.1", 0), profile)) as provider,
    ):
        from tensorzero import _start_http_gateway

        path = Path(d) / "tensorzero.toml"
        path.write_text(
            config(profile).replace("0.0.0.0:3000", "127.0.0.1:0").replace("provider:8080", f"127.0.0.1:{provider[1]}")
        )
        gateway = _start_http_gateway(
            config_file=str(path), clickhouse_url=None, postgres_url=None, valkey_url=None, async_setup=False
        )
        try:
            url = urlsplit(gateway.base_url)
            require(url.scheme == "http" and ip_address(url.hostname).is_loopback and url.port, "expected loopback")
            receipt = probe((url.hostname, url.port), provider, profile=profile, embedded=True)
            validate(receipt, profile)
        finally:
            gateway.close()
    return {"engine": "python-local-http", "version": build, "image_qualification": False, "probe": receipt}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=PROFILES, default="current")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    receipt = run(args.profile)
    with args.output.open("x") as out:
        print(json.dumps(receipt, sort_keys=True, indent=2), file=out)
