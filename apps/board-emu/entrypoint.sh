#!/bin/bash
set -euo pipefail

echo "=========================================================="
echo "  NearDesk Sovereign Jetson Nano Board Booting             "
echo "  Platform: NVIDIA Jetson Nano (4GB Unified LPDDR4)       "
echo "  L4T Release: R32.7.1 (BOARD: t210ref)                   "
echo "=========================================================="

STATE_DIR="${STATE_DIR:-/home/jetson/.config/neardesk}"
DATA_DIR="${DATA_DIR:-/home/jetson/data}"
WORKSPACE_DIR="${DESK_ROOT:-/home/jetson/workspace}"
HOST_PORT="${HOST_PORT:-8000}"

mkdir -p "$STATE_DIR" "$DATA_DIR" "$WORKSPACE_DIR"

# The board's serial: JetsonNano + 8 uppercase hex digits. Assigned once and
# kept on the board's own disk, so this board keeps its serial across
# restarts and two boards never answer with the same name.
BOARD_ID="${NEARDESK_BOARD_ID:-}"
if ! [[ "$BOARD_ID" =~ ^JetsonNano[0-9A-F]{8}$ ]]; then
    SERIAL_FILE="$DATA_DIR/board_id"
    if [ -f "$SERIAL_FILE" ] && grep -qE '^JetsonNano[0-9A-F]{8}$' "$SERIAL_FILE"; then
        BOARD_ID="$(tr -d '[:space:]' < "$SERIAL_FILE")"
    else
        BOARD_ID="JetsonNano$(od -An -tx1 -N4 /dev/urandom | tr -d ' \n' | tr 'a-f' 'A-F')"
        printf '%s\n' "$BOARD_ID" > "$SERIAL_FILE"
    fi
fi
export NEARDESK_BOARD_ID="$BOARD_ID"
echo "==> Board serial: $BOARD_ID"

# Initialize README in workspace if empty
if [ ! -f "$WORKSPACE_DIR/README.md" ]; then
  cat <<'EOF' > "$WORKSPACE_DIR/README.md"
# NearDesk NVIDIA Jetson Nano Edge Station (Test Board)

Welcome to the sovereign edge operator environment.
- Hardware: NVIDIA Jetson Nano Developer Kit (4GB)
- OS: Linux for Tegra (L4T R32.7.1)
- Operator: jetson (UID 1000)
- Workspace: /home/jetson/workspace
- Telemetry: Tegra Maxwell GPU (128 CUDA cores), thermals, power mode (10W_DEFAULT)
EOF
fi

# The board starts unpaired, like a physical Jetson out of the box: the API
# creates its (unowned) pairing state on first run. Whoever claims the pairing
# code from a signed-in desk becomes its owner; nothing is preset here.
PAIRING_FILE="$DATA_DIR/pairing_state.json"

# Also link into STATE_DIR for compatibility
ln -sf "$PAIRING_FILE" "$STATE_DIR/pairing_state.json" 2>/dev/null || cp "$PAIRING_FILE" "$STATE_DIR/pairing_state.json"

API_PID=""
AGENT_PID=""

cleanup() {
  echo "==> Shutting down NearDesk Jetson Nano services..."
  if [ -n "$AGENT_PID" ]; then
    kill -TERM "$AGENT_PID" 2>/dev/null || true
  fi
  if [ -n "$API_PID" ]; then
    kill -TERM "$API_PID" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
  echo "==> NearDesk services stopped."
}
trap cleanup EXIT INT TERM

# Start NearDesk Core Board API (FastAPI)
echo "==> Starting NearDesk Core API on 0.0.0.0:8000 (single worker for lean memory)..."
cd /opt/neardesk/api
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --loop asyncio &
API_PID=$!

# Wait for Board API healthcheck
echo "==> Awaiting API readiness..."
ready=0
for i in $(seq 1 40); do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=1)" 2>/dev/null; then
    ready=1
    break
  fi
  sleep 0.5
done

if [ "$ready" -ne 1 ]; then
  echo "ERROR: NearDesk Core API failed to start on 0.0.0.0:8000!" >&2
  exit 1
fi
echo "==> NearDesk Core API is HEALTHY on port 8000."

# Start NearDesk Board Agent (WebSocket Daemon for streaming tegrastats & command execution)
echo "==> Starting NearDesk Board Agent (WS relay)..."
export NEARDESK_WS_URL="ws://127.0.0.1:8000/v1/agent/ws"
export NEARDESK_BOARD_ID="$BOARD_ID"
cd /opt/neardesk/board-agent
python -m neardesk_agent &
AGENT_PID=$!

echo "==> Jetson Nano Board online and operational (ID: $BOARD_ID)!"
echo "==> Listening on container port 8000 (mapped to the host ports of this board)"

# Keep container running and wait on the API process
wait "$API_PID"
