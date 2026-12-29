#!/usr/bin/env bash
# Start Jarvis and start him again whenever he stops answering.
# Run by jarvis.service, which also starts this after the server restarts.
set -uo pipefail

# In a function, because an update can replace this file while it runs.
main() {
    cd "$(dirname "$0")/../.." || exit 1
    local missed=0 pause="${JARVIS_CHECK_SECONDS:-15}"
    local lock="$OPENJARVIS_HOME/update.lock"
    # -n: an update restarts him by itself, so leave him alone meanwhile.
    # -o: what start.sh starts must not hold the lock for good.
    flock -n -o "$lock" bash .devcontainer/start.sh
    while sleep "$pause"; do
        if curl -fsS -m 10 -o /dev/null http://127.0.0.1:8000/health 2>/dev/null; then
            missed=0
            continue
        fi
        # One slow answer is no reason to interrupt him.
        ((++missed >= 4)) || continue
        missed=0
        echo "Jarvis does not answer, starting him again"
        # [j]: or this would find and stop itself too.
        flock -n -o "$lock" bash -c '
            pkill -KILL -f "[j]arvis serve --host 127.0.0.1 --port 8000"
            exec bash .devcontainer/start.sh'
    done
}

main "$@"
