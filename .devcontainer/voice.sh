#!/usr/bin/env bash
# Fetch the models for speaking (about 350 MB) and listening (about 480 MB).
# Skips files that are already complete.
set -euo pipefail
PYTHON="$(cd "$(dirname "$0")/.." && pwd)/.venv/bin/python"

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

# Kept in our own folder and named in the config: by default Jarvis downloads it
# while starting, and could then not start at all when that download fails.
WHISPER="$OPENJARVIS_HOME/voices/whisper-small.en"
if [[ ! -s "$WHISPER/model.bin" || ! -s "$WHISPER/config.json" || ! -s "$WHISPER/tokenizer.json" ]]; then
    echo "==> Fetching the model that understands speech"
    if timeout 600 "$PYTHON" -c '
import sys
from faster_whisper import download_model
download_model("small.en", output_dir=sys.argv[1])
' "$WHISPER.part"; then
        rm -rf "$WHISPER"
        mv "$WHISPER.part" "$WHISPER"
        rm -rf "$OPENJARVIS_HOME/voices/whisper-base"
    else
        echo "Could not fetch it; trying again at the next update." >&2
        # The older, weaker one is still better than none.
        OLD="$OPENJARVIS_HOME/voices/whisper-base"
        if [[ -s "$OLD/model.bin" ]]; then WHISPER="$OLD"; fi
    fi
fi
"$(dirname "$PYTHON")/jarvis" config set speech.model "$WHISPER"
