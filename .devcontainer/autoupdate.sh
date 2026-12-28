#!/usr/bin/env bash
# Keep Jarvis on the newest main: look for merged changes every minute.
# Started by start.sh; progress is in $OPENJARVIS_HOME/update.log.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export GIT_TERMINAL_PROMPT=0

# Only one watcher at a time. Updates run without the lock (9>&-), because
# the server they start would otherwise hold it for good.
exec 9>"$OPENJARVIS_HOME/autoupdate.lock"
flock -n 9 || exit 0

failed="${1:-}"
failed_at=$SECONDS
while true; do
    # A failure may have been a network problem, so try again after a while.
    ((SECONDS - failed_at < 600)) || failed=""
    # A connection that hangs must not stop the watching for good.
    if timeout 60 git fetch -q origin main 9>&-; then
        built="$(cat "$OPENJARVIS_HOME/built-commit" 2>/dev/null)"
        target="$(git rev-parse HEAD origin/main | tr '\n' ' ')"
        if [[ "$target" != "$failed" ]] && {
            [[ "$built" != "$(git rev-parse HEAD)" ]] ||
                ! git merge-base --is-ancestor origin/main HEAD
        }; then
            echo "$(date): updating"
            if bash .devcontainer/update.sh 9>&-; then
                failed=""
            else
                # Do not repeat a failing build all the time.
                failed="$(git rev-parse HEAD origin/main | tr '\n' ' ')"
                echo "$(date): update failed, trying again in 10 minutes"
            fi
            # The update may have replaced this script.
            exec 9>&-
            exec bash .devcontainer/autoupdate.sh "$failed"
        fi
    fi
    sleep "${JARVIS_UPDATE_SECONDS:-60}" 9>&-
done
