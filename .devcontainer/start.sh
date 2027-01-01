#!/usr/bin/env bash
# Start Ollama and the Jarvis web page. Safe to run again at any time.
set -euo pipefail

# The codespace runs this in a terminal that closes when it ends. That hangs up
# on anything started in the last moment, before setsid and nohup take effect.
trap '' HUP

# Leave one core free: a model using all of them nearly stops whenever anything
# else in the codespace is busy.
cores=$(nproc)
export JARVIS_NUM_THREADS=$((cores > 1 ? cores - 1 : 1))
cd "$(dirname "$0")/.."

wait_for() {
    local url="$1" name="$2" log="$3"
    for _ in $(seq 1 450); do
        curl -fsS -o /dev/null "$url" 2>/dev/null && return 0
        sleep 0.2
    done
    echo "$name did not start. Last log lines from $log:" >&2
    tail -n 30 "$log" >&2
    return 1
}

# Merged changes install themselves; does nothing if already watching. Runs at
# the end even when something below fails, because an update may be the cure.
watch_for_updates() {
    setsid nohup bash .devcontainer/autoupdate.sh \
        >>"$OPENJARVIS_HOME/update.log" 2>&1 </dev/null &
}
[[ "${1:-}" == "--ollama-only" ]] || trap watch_for_updates EXIT

if ! curl -fsS -o /dev/null http://127.0.0.1:11434/api/version 2>/dev/null; then
    # Never unload the model: loading it again can take a minute.
    OLLAMA_KEEP_ALIVE=-1 setsid nohup ollama serve >"$OPENJARVIS_HOME/ollama.log" 2>&1 </dev/null &
fi
wait_for http://127.0.0.1:11434/api/version Ollama "$OPENJARVIS_HOME/ollama.log"
[[ "${1:-}" == "--ollama-only" ]] && exit 0

# He remembers the user, unless that was already chosen in the config.
if ! grep -q '^\[\(memory\|tools\.storage\)\]' "$OPENJARVIS_HOME/config.toml" 2>/dev/null; then
    .venv/bin/jarvis config set tools.storage.enabled true || true
fi

if ! curl -fsS -o /dev/null http://127.0.0.1:8000/health 2>/dev/null; then
    setsid nohup .venv/bin/jarvis serve --host 127.0.0.1 --port 8000 \
        >"$OPENJARVIS_HOME/server.log" 2>&1 </dev/null &
fi
wait_for http://127.0.0.1:8000/health Jarvis "$OPENJARVIS_HOME/server.log"

# Wake him up now. Loading his mind, voice and hearing takes a while, and the
# first real question should not have to wait for that.
warm_up() {
    local api=http://127.0.0.1:8000/v1 sound
    sound="$(mktemp)"
    # Voice first: the page waits for it, and the model keeps every core busy.
    curl -sf -o "$sound" "$api/speech/synthesize" \
        -H 'Content-Type: application/json' -d '{"text":"I am ready.","voice_id":"jarvis"}' &&
        curl -s -o /dev/null -F "file=@$sound;filename=ready.wav" "$api/speech/transcribe"
    rm -f "$sound"
    curl -s -o /dev/null "$api/chat/completions" \
        -H 'Content-Type: application/json' \
        -d '{"model":"qwen3.5:2b","stream":true,"use_tools":false,"spoken":true,"messages":[{"role":"user","content":"Hello"}]}'
}
export -f warm_up
setsid nohup bash -c warm_up >/dev/null 2>&1 </dev/null &

echo "Jarvis is ready on port 8000 (see the Ports tab)."
if [[ -n "${CODESPACE_NAME:-}" ]]; then
    echo "https://$CODESPACE_NAME-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
