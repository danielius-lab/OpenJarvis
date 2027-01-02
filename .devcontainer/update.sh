#!/usr/bin/env bash
# Update a running Jarvis: get the newest main, rebuild, restart.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"

# One update at a time: this can be started by hand while autoupdate.sh runs it.
if [[ "${1:-}" != "--pulled" ]]; then
    exec 8>"$OPENJARVIS_HOME/update.lock"
    flock -n 8 || { echo "Waiting for a running update to finish..."; flock 8; }
fi

# Restart from the new copy after pulling; bash must not read a changing file.
if [[ "${1:-}" != "--pulled" ]]; then
    # Building the page rewrites this tracked file, which could block the pull.
    git checkout -q -- frontend/tsconfig.tsbuildinfo || true
    if ! git pull --no-rebase --no-edit origin main; then
        git merge --abort 2>/dev/null || true
        echo "Could not combine main with the edits in this codespace." >&2
        echo "Nothing was changed. Commit your edits or ask for help." >&2
        exit 1
    fi
    exec bash .devcontainer/update.sh --pulled
fi

# --inexact keeps the Rust extension that setup.sh built separately.
uv sync --inexact --extra server --extra voice-onnx --extra speech
bash .devcontainer/voice.sh
bash .devcontainer/claude.sh

echo "==> Building the web page"
(cd frontend && npm run build)

echo "==> Restarting Jarvis"
pkill -f "jarvis serve --host 127.0.0.1 --port 8000" || true
for _ in $(seq 1 20); do
    pgrep -f "jarvis serve --host 127.0.0.1 --port 8000" >/dev/null || break
    sleep 1
done
git rev-parse HEAD >"$OPENJARVIS_HOME/built-commit"
# A model server from before the update may still unload its model when idle.
pkill -x ollama || true
sleep 2
bash .devcontainer/start.sh 8>&-
bash .devcontainer/check.sh
echo "Updated. Refresh the Jarvis page."
