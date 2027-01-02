#!/usr/bin/env bash
# Say in plain words which version runs and whether the online brain works.
set -uo pipefail
cd "$(dirname "$0")/.."
api=http://127.0.0.1:8000

echo
echo "===== Jarvis check ====="
echo "Version:      $(git log -1 --format='%h, %cd' --date=format:'%d %b %H:%M')"
if curl -fsS -o /dev/null "$api/health" 2>/dev/null; then
    echo "Jarvis:       running"
else
    echo "Jarvis:       NOT running"
fi
hearing="$(curl -s -m 90 "$api/v1/speech/health")"
if [[ "$hearing" == *'"available":true'* ]]; then
    echo "Hearing:      works"
else
    echo "Hearing:      NOT working. ${hearing:-No answer.}"
fi
echo "Free space:   $(df -h --output=avail /workspaces 2>/dev/null | tail -1 | tr -d ' ')"
if [[ -z "${GROQ_API_KEY:-}" ]]; then
    echo "Online brain: NO KEY. Add the Codespaces secret GROQ_API_KEY with access"
    echo "              to this repository, then stop and reopen the codespace."
else
    # The key goes in through stdin, so it never shows in the process list.
    code="$(printf 'header = "Authorization: Bearer %s"\n' "$GROQ_API_KEY" |
        curl -s -m 15 -o /dev/null -w '%{http_code}' -K - https://api.groq.com/openai/v1/models)"
    case "$code" in
        200) echo "Online brain: key works" ;;
        401 | 403) echo "Online brain: Groq REFUSED the key ($code). Create a new one." ;;
        *) echo "Online brain: could not reach Groq ($code). Try again later." ;;
    esac
    curl -s "$api/v1/models" | grep -q '"groq/' ||
        echo "              But Jarvis does not see the key: stop and reopen the codespace."
fi
plan="$(curl -s -m 20 "$api/v1/apps/claude")"
if [[ "$plan" == *'"signed_in":true'* ]]; then
    echo "Claude plan:  signed in"
else
    echo "Claude plan:  not signed in, so hard questions use the free brain"
fi
echo "========================"
