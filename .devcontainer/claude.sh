#!/usr/bin/env bash
# Claude Code, which answers hard questions with the user's own Claude plan.
#   claude.sh          install it or bring it up to date
#   claude.sh login    sign in (the user does this; Claude Code keeps the sign-in)
#   claude.sh logout   sign out, so that Jarvis stops using the plan
# The server looks for the sign-in in the same folder: server/claude_plan.py.
set -uo pipefail
export PATH="$HOME/.local/bin:$PATH"
export CLAUDE_CONFIG_DIR="$OPENJARVIS_HOME/claude"
# With a key in the environment Claude Code would bill that, not use the plan.
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
mkdir -p "$CLAUDE_CONFIG_DIR" && chmod 700 "$CLAUDE_CONFIG_DIR"

install() {
    echo "==> Installing Claude Code"
    curl -fsSL --max-time 30 https://claude.ai/install.sh | timeout 300 bash
}

case "${1:-}" in
    login)
        command -v claude >/dev/null || install
        echo "Your browser will not open by itself. Copy the link below (do not click it),"
        echo "paste it into Google Chrome, and check there that it is your own Claude account."
        # By itself it opens the browser that the codespace is in, which may be
        # signed in to somebody else's Claude account.
        BROWSER=/bin/true claude auth login && echo "Done. Go back to Jarvis and press Check again in Settings."
        ;;
    logout) claude auth logout ;;
    *)
        # Jarvis works without it, so a failure here must not stop an update.
        if command -v claude >/dev/null; then
            timeout 300 claude update || echo "Could not update Claude Code." >&2
        else
            install || echo "Could not install Claude Code." >&2
        fi
        exit 0
        ;;
esac
