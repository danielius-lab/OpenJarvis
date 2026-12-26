#!/usr/bin/env bash
# Update a running Jarvis: get the newest main, rebuild, restart.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"

# Restart from the new copy after pulling; bash must not read a changing file.
if [[ "${1:-}" != "--pulled" ]]; then
    git pull --no-rebase --no-edit origin main
    exec bash .devcontainer/update.sh --pulled
fi

# --inexact keeps the Rust extension that setup.sh built separately.
uv sync --inexact --extra server --extra voice-onnx
bash .devcontainer/voice.sh

echo "==> Building the web page"
(cd frontend && npm run build)

echo "==> Restarting Jarvis"
pkill -f "jarvis serve --host 127.0.0.1 --port 8000" || true
for _ in $(seq 1 20); do
    pgrep -f "jarvis serve --host 127.0.0.1 --port 8000" >/dev/null || break
    sleep 1
done
bash .devcontainer/start.sh
echo "Updated. Refresh the Jarvis page with Ctrl+Shift+R."
