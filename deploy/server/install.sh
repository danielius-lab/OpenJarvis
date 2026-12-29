#!/usr/bin/env bash
# Put Jarvis on a server of his own, where he stays on day and night.
# For a fresh Ubuntu 24.04 with 8 GB of memory, as root:
#   bash <(curl -fsSL https://raw.githubusercontent.com/danielius-lab/OpenJarvis/main/deploy/server/install.sh)
# Safe to run again: it keeps the key, chats and settings.
# Everything is in main, so a download that stops halfway runs nothing.
set -euo pipefail

REPO="${JARVIS_REPO:-https://github.com/danielius-lab/OpenJarvis.git}"
JARVIS_USER=jarvis
HOME_DIR=/home/$JARVIS_USER
APP="$HOME_DIR/OpenJarvis"
KEYS=/etc/jarvis.env

say() { printf '\n==> %s\n' "$*"; }
as_jarvis() {
    runuser -u "$JARVIS_USER" -- env HOME="$HOME_DIR" \
        PATH="$HOME_DIR/.cargo/bin:/usr/local/bin:/usr/bin:/bin" \
        OPENJARVIS_HOME="$HOME_DIR/.openjarvis" \
        OLLAMA_MODELS="$HOME_DIR/.ollama-models" "$@"
}

ask_for_key() {
    if [[ -s "$KEYS" ]]; then
        return
    fi
    local key="${GROQ_API_KEY:-}"
    if [[ -z "$key" ]]; then
        echo
        echo "Paste your Groq key (from https://console.groq.com/keys) and press Enter."
        echo "You will not see it while pasting. That is normal."
        read -rsp "Groq key: " key </dev/tty
        echo
    fi
    if [[ ! "$key" =~ ^gsk_[A-Za-z0-9]+$ ]]; then
        echo "That does not look like a Groq key. It starts with gsk_. Run this again." >&2
        exit 1
    fi
    (umask 077 && printf 'GROQ_API_KEY=%s\n' "$key" >"$KEYS")
}

install_programs() {
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q
    # fail2ban blocks strangers who keep guessing the server's password.
    apt-get install -y -q build-essential ca-certificates curl fail2ban git \
        python3 python3-venv unattended-upgrades xz-utils zstd

    if ! command -v uv >/dev/null; then
        python3 -m venv /opt/uv
        /opt/uv/bin/pip install -q uv
        ln -sf /opt/uv/bin/uv /opt/uv/bin/uvx /usr/local/bin/
    fi

    if [[ "$(node -v 2>/dev/null)" != v22.* ]]; then
        local base=https://nodejs.org/dist/latest-v22.x arch file tmp
        case "$(uname -m)" in
            x86_64) arch=x64 ;;
            aarch64) arch=arm64 ;;
            *) echo "This kind of server is not supported: $(uname -m)" >&2; exit 1 ;;
        esac
        tmp="$(mktemp -d)"
        curl -fsSL -o "$tmp/sums" "$base/SHASUMS256.txt"
        file="$(grep -o "node-v22[0-9.]*-linux-$arch.tar.xz" "$tmp/sums")"
        curl -fsSL -o "$tmp/$file" "$base/$file"
        (cd "$tmp" && grep " $file\$" sums | sha256sum --check --quiet)
        tar -xJf "$tmp/$file" -C /usr/local --strip-components=1 --no-same-owner
        rm -rf "$tmp"
    fi

    if ! command -v ollama >/dev/null; then
        curl -fsSL https://ollama.com/install.sh | sh
    fi
    # start.sh runs it with Jarvis's own settings; two would fight for the port.
    systemctl disable --now ollama 2>/dev/null || true
}

install_jarvis() {
    id "$JARVIS_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$JARVIS_USER"
    [[ -d "$APP/.git" ]] || as_jarvis git clone -q "$REPO" "$APP"
    if [[ ! -x "$HOME_DIR/.cargo/bin/cargo" ]]; then
        as_jarvis bash -c "set -o pipefail; curl --proto '=https' --tlsv1.2 -fsSL https://static.rust-lang.org/rustup/rustup-init.sh |
            sh -s -- -y --no-modify-path --profile minimal --default-toolchain 1.89"
    fi
    if [[ -s "$HOME_DIR/.openjarvis/built-commit" ]]; then
        echo "Already installed; he updates himself."
        return
    fi
    # Only for the setup: the service starts its own.
    as_jarvis bash "$APP/.devcontainer/setup.sh"
    pkill -u "$JARVIS_USER" -x ollama || true
}

install_service() {
    install -m 644 "$APP/deploy/server/jarvis.service" /etc/systemd/system/jarvis.service
    systemctl daemon-reload
    systemctl enable -q jarvis
    systemctl restart jarvis
    for _ in $(seq 1 180); do
        curl -fsS -m 5 -o /dev/null http://127.0.0.1:8000/health 2>/dev/null && return
        sleep 1
    done
    echo "Jarvis did not start. The reason should be here:" >&2
    journalctl -u jarvis -n 30 --no-pager >&2
    exit 1
}

# Jarvis has no password, so he is never put on the open internet: only
# computers signed in to the owner's own Tailscale can reach him.
connect_privately() {
    command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh
    echo "If a link appears below, open it on your computer and sign in."
    tailscale up --hostname=jarvis
    tailscale serve --bg 8000
}

main() {
    if [[ "$(id -u)" -ne 0 ]]; then
        echo "Run this as root." >&2
        exit 1
    fi
    ask_for_key
    say "1 of 4: installing the programs Jarvis needs"
    install_programs
    say "2 of 4: installing Jarvis (this takes a while)"
    install_jarvis
    say "3 of 4: starting Jarvis"
    install_service
    say "4 of 4: making a private address for him"
    connect_privately
    local name
    name="$(tailscale status --json | python3 -c \
        'import json, sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
    say "Done. Jarvis stays on now."
    echo "Install Tailscale on your computer, sign in the same way, then open:"
    echo "    https://$name"
}

main "$@"
