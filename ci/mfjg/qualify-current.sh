#!/usr/bin/env bash
# Uses only disposable containers on an internal network. No host ports or keys.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
profile=current
if [[ "${1:-}" == --profile ]]; then
  profile="${2:-}"
  case "$profile" in
    current|historical) shift 2 ;;
    *) echo 'Expected --profile current or historical.' >&2; exit 2 ;;
  esac
fi
if [[ $# != 2 ]]; then
  echo 'Usage: qualify-current.sh [--profile current|historical] IMMUTABLE_IMAGE NEW_RECEIPT_DIRECTORY' >&2
  exit 2
fi
image="$1"
[[ "$image" =~ ^sha256:[0-9a-f]{64}$ || "$image" =~ ^[a-z0-9][a-zA-Z0-9:._/-]*@sha256:[0-9a-f]{64}$ ]] || {
  echo 'Gateway image must be an immutable local image ID or registry digest.' >&2
  exit 2
}
# No implicit pull: image acquisition/build and host admission are separate steps.
docker image inspect "$image" >/dev/null
provider_image="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["synthetic_provider_image"])' "$here/baseline.json")"
[[ "$provider_image" =~ ^python@sha256:[0-9a-f]{64}$ ]] || exit 2
docker image inspect "$provider_image" >/dev/null
mkdir -m 700 -- "$2"
receipt="$(cd -- "$2" && pwd -P)"
prefix="mfjg-tz-current-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
network=""
provider=""
gateway=""
client=""
cleanup() {
  local status=$?
  local cleanup_failed=0
  trap - EXIT INT TERM
  if [[ -n "$gateway" ]]; then
    docker logs "$gateway" >"$receipt/gateway.log" 2>&1 || true
  fi
  for id in "$client" "$gateway" "$provider"; do
    if [[ -n "$id" ]] && ! docker rm -f "$id" >/dev/null 2>&1; then
      cleanup_failed=1
    fi
  done
  if [[ -n "$network" ]] && ! docker network rm "$network" >/dev/null 2>&1; then
    cleanup_failed=1
  fi
  python3 - "$status" "$cleanup_failed" "$network" "$client" "$gateway" "$provider" >"$receipt/cleanup.json" <<'PY'
import json, sys
status, failed, network, client, gateway, provider = sys.argv[1:]
print(json.dumps({'test_exit_status': int(status), 'cleanup_complete': failed == '0',
                  'network_id': network, 'container_ids': [client, gateway, provider]}))
PY
  if [[ "$status" == 0 && "$cleanup_failed" != 0 ]]; then
    echo "Synthetic test resources need cleanup; see $receipt/cleanup.json" >&2
    status=1
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# The gateway and probe run as non-root users. Stage only the three synthetic
# inputs with readable permissions, even for private checkouts and umask 077.
cp "$here/current_parity.py" "$here/current_fixture.py" "$receipt/"
python3 -B "$receipt/current_parity.py" --profile "$profile" --config >"$receipt/tensorzero.toml"
chmod 0444 "$receipt/current_parity.py" "$receipt/current_fixture.py" "$receipt/tensorzero.toml"
python3 - "$image" "$provider_image" >"$receipt/images.json" <<'PY'
import json, subprocess, sys

def identity(ref):
    template = '{{.Id}} {{.Architecture}} {{.Os}}'
    digest, arch, os = subprocess.check_output(
        ['docker', 'image', 'inspect', ref, '--format', template], text=True
    ).split()
    return {'ref': ref, 'id': digest, 'arch': arch, 'os': os}

gateway, provider = map(identity, sys.argv[1:])
version = subprocess.check_output(['docker', 'version', '--format', '{{.Server.Version}}'], text=True)
print(json.dumps({'gateway': gateway, 'provider': provider, 'daemon': version.strip()}))
PY
network="$(docker network create --internal --label mfjg.purpose=current-parity "$prefix")"
common=(--pull=never --network "$network" --label mfjg.purpose=current-parity --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 128)
scripts=(--mount "type=bind,source=$receipt/current_parity.py,target=/work/current_parity.py,readonly"
         --mount "type=bind,source=$receipt/current_fixture.py,target=/work/current_fixture.py,readonly")
provider="$(docker create "${common[@]}" --name "$prefix-provider" --network-alias provider \
  --memory 128m --cpus 0.25 --user 65534:65534 \
  "${scripts[@]}" \
  "$provider_image" python3 -B /work/current_parity.py --profile "$profile" --provider)"
gateway="$(docker create "${common[@]}" --name "$prefix-gateway" --network-alias gateway \
  --env TENSORZERO_DISABLE_PSEUDONYMOUS_USAGE_ANALYTICS=1 --memory 1g --cpus 1 --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --mount "type=bind,source=$receipt/tensorzero.toml,target=/app/config/tensorzero.toml,readonly" \
  "$image" --config-file /app/config/tensorzero.toml)"
client="$(docker create "${common[@]}" --name "$prefix-client" --memory 128m --cpus 0.25 \
  --user 65534:65534 "${scripts[@]}" \
  "$provider_image" python3 -B /work/current_parity.py --profile "$profile" --probe)"
docker start "$provider" "$gateway" >/dev/null
docker start --attach "$client" >"$receipt/current.json" 2>"$receipt/probe.log"
status="$(docker inspect "$client" --format '{{.State.ExitCode}}')"
[[ "$status" == 0 ]]
python3 -B "$receipt/current_parity.py" --profile "$profile" --validate "$receipt/current.json"
