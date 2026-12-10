#!/bin/sh
set -eu
cd "$(dirname "$0")"

if ! command -v parec >/dev/null; then
    echo "Install libpulse (provides parec) before running the installer." >&2
    exit 1
fi

venv="${XDG_DATA_HOME:-$HOME/.local/share}/voice-type/venv"
launcher="$HOME/.local/bin/voice-type"
if [ -e "$launcher" ] && [ "$(readlink "$launcher" || true)" != "$venv/bin/voice-type" ]; then
    echo "An existing program occupies $launcher. Move it before installing." >&2
    exit 1
fi
if command -v uv >/dev/null; then
    uv venv --allow-existing --python python3 "$venv"
    uv pip install --python "$venv/bin/python" --reinstall-package voice-type .
else
    python3 -m venv "$venv"
    "$venv/bin/python" -m pip install .
fi

mkdir -p "$HOME/.local/bin"
ln -sfn "$venv/bin/voice-type" "$launcher"
"$launcher" device
"$launcher" download
"$launcher" device --warmup
scripts/install-desktop

units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
install -Dm644 systemd/voice-type.service "$units/voice-type.service"
systemctl --user daemon-reload
systemctl --user enable voice-type.service
systemctl --user restart voice-type.service
echo "Voice Type is installed. Focus a text field and use the Voice Type shortcut."
