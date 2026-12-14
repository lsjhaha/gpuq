# GPUQ Web sandbox deployment

Use this recipe when someone asks an agent to try GPUQ on Linux or WSL2. It starts a local web server with three simulated hosts, a CPU regression example, and a sample transfer learning matrix. The user gets a working URL. Keep real server credentials and existing GPUQ instances separate.

## 1. Choose a free port and a new directory

Use Bash, Python 3.10 or 3.11 with venv support (or venv plus a separate pip with the `--python` option), curl, tar and sha256sum. Use the current user account. If the user already has this demo running, check its URL before starting another copy. Use the same shell for the blocks below. Stop on any error.

```bash
set -eu
umask 077
for py in python3.11 python3.10 python3; do
  if "$py" -c 'import sys, venv; assert sys.version_info[:2] in [(3,10),(3,11)]' 2>/dev/null; then break; fi
done
"$py" -c 'import sys, venv; assert sys.version_info[:2] in [(3,10),(3,11)]'
port=5182
while ! "$py" -c 'import socket,sys; socket.socket().bind(("127.0.0.1",int(sys.argv[1])))' "$port" 2>/dev/null; do
  port=$((port+1))
  test "$port" -le 5202
done
mkdir -p "$HOME/.local/share"
root=$(mktemp -d "$HOME/.local/share/gpuq-demo.XXXXXXXX")
cd "$root"
```

## 2. Verify the release and install its Python dependencies

```bash
release=https://github.com/lsjhaha/gpuq/releases/download/v0.4.0
archive=gpuq-web-v0.4.0.tar.gz
curl -fsSLO "$release/$archive"
curl -fsSLO "$release/SHA256SUMS"
awk -v name="$archive" '$2 == name {print $1 "  " name}' SHA256SUMS | sha256sum -c -
tar -xzf "$archive"
cd gpuq-web-v0.4.0
if "$py" -c 'import ensurepip' 2>/dev/null; then
  "$py" -m venv .venv
  .venv/bin/python -m pip install -r backend/requirements.txt
elif python3 -m pip --help 2>/dev/null | grep -q -- '--python '; then
  "$py" -m venv --without-pip .venv
  python3 -m pip --python .venv/bin/python install -r backend/requirements.txt
else
  echo "Install venv support for $py or use pip 22.3+ with --python." >&2
  exit 1
fi
```

## 3. Start on loopback and check the instance

Use a persistent terminal or a user process manager if the agent's terminal cleans up background jobs on exit. Keep the working directory and environment below.

```bash
export PYTHON="$PWD/.venv/bin/python"
export GPUQ_V2_STATE="$root/state" GPUQ_V2_MODE=sandbox GPUQ_V2_PORT="$port"
export GPUQ_WEB_API_URL="http://127.0.0.1:$port"
export NO_PROXY="localhost,127.0.0.1" no_proxy="localhost,127.0.0.1"
nohup ./start.sh >"$root/server.log" 2>&1 </dev/null &
pid=$!
echo "$pid" >"$root/server.pid"
for i in {1..60}; do
  kill -0 "$pid"
  if curl -fsS "$GPUQ_WEB_API_URL/health" >/dev/null 2>&1; then break; fi
  sleep 1
done
kill -0 "$pid"
curl -fsS "$GPUQ_WEB_API_URL/" >/dev/null
curl -fsS "$GPUQ_WEB_API_URL/api/v2/capabilities" | "$PYTHON" -c 'import sys,json; assert json.load(sys.stdin)["mode"] == "sandbox"'
```

## 4. Load and verify the example

```bash
./scripts/gpuq-web import docs/examples/transfer.json --key demo/transfer/v1 > "$root/demo.json"
"$PYTHON" - "$root/demo.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    sheet = json.load(f)["grid"]["sheets"][0]
assert (sheet["complete_cells"], sheet["applicable"]) == (18, 24)
PY
echo "$GPUQ_WEB_API_URL/#/experiments?project=Vision%20Lab&protocol=transfer-v1"
echo "Directory: $root   PID: $pid   Log: $root/server.log"
```

Check the URL again after the launch command returns. Report the URL, the 18/24 result, the installation directory and how to stop this process. If running remotely, give the user an SSH port-forwarding command for the chosen port. Keep GPUQ on loopback. To stop the demo, confirm that the recorded PID still belongs to this installation before sending SIGTERM.

When the user requests real GPU scheduling, follow [Connect your servers](README.md#connect-your-servers) with their host allowlist and workspace. Keep the sample import in sandbox mode.
