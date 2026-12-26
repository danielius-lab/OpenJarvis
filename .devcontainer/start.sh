#!/usr/bin/env bash
# Start Ollama and the Jarvis web page. Safe to run again at any time.
set -euo pipefail

# Leave one core free: a model using all of them nearly stops whenever anything
# else in the codespace is busy.
cores=$(nproc)
export JARVIS_NUM_THREADS=$((cores > 1 ? cores - 1 : 1))
cd "$(dirname "$0")/.."

wait_for() {
    local url="$1" name="$2" log="$3"
    for _ in $(seq 1 90); do
        curl -fsS -o /dev/null "$url" 2>/dev/null && return 0
        sleep 1
    done
    echo "$name did not start. Last log lines from $log:" >&2
    tail -n 30 "$log" >&2
    return 1
}

if ! curl -fsS -o /dev/null http://127.0.0.1:11434/api/version 2>/dev/null; then
    # Never unload the model: loading it again can take a minute.
    OLLAMA_KEEP_ALIVE=-1 setsid nohup ollama serve >"$OPENJARVIS_HOME/ollama.log" 2>&1 </dev/null &
fi
wait_for http://127.0.0.1:11434/api/version Ollama "$OPENJARVIS_HOME/ollama.log"
[[ "${1:-}" == "--ollama-only" ]] && exit 0

if ! curl -fsS -o /dev/null http://127.0.0.1:8000/health 2>/dev/null; then
    setsid nohup .venv/bin/jarvis serve --host 127.0.0.1 --port 8000 \
        >"$OPENJARVIS_HOME/server.log" 2>&1 </dev/null &
fi
wait_for http://127.0.0.1:8000/health Jarvis "$OPENJARVIS_HOME/server.log"

# Say hello to him now. Loading the model and reading his instructions can take
# a minute, and the first real question should not have to wait for that.
setsid nohup curl -s -o /dev/null http://127.0.0.1:8000/v1/chat/completions \
    -H 'Content-Type: application/json' \
    -d '{"model":"qwen3.5:2b","stream":true,"use_tools":false,"messages":[{"role":"user","content":"Hello"}]}' \
    >/dev/null 2>&1 </dev/null &

# Merged changes install themselves; does nothing if already watching.
setsid nohup bash .devcontainer/autoupdate.sh \
    >>"$OPENJARVIS_HOME/update.log" 2>&1 </dev/null &

echo "Jarvis is ready on port 8000 (see the Ports tab)."
if [[ -n "${CODESPACE_NAME:-}" ]]; then
    echo "https://$CODESPACE_NAME-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
