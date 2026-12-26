#!/usr/bin/env bash
# Fetch the voice model (about 350 MB). Skips files that are already complete.
set -euo pipefail

DIR="$OPENJARVIS_HOME/voices/kokoro-onnx"
URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
mkdir -p "$DIR"
cd "$DIR"

fetch() {
    local name="$1" sum="$2"
    [[ -f "$name" ]] && echo "$sum  $name" | sha256sum --check --status && return 0
    curl -fL --retry 3 --progress-bar -o "$name.part" "$URL/$name"
    echo "$sum  $name.part" | sha256sum --check --quiet
    mv "$name.part" "$name"
}

echo "==> Fetching Jarvis's voice"
fetch kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
fetch voices-v1.0.bin bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d
