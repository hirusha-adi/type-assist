#!/bin/sh
set -eu
cd "$(dirname "$0")"

if ! command -v parec >/dev/null; then
    echo "Install libpulse (provides parec) before running the installer." >&2
    exit 1
fi

cmake -S desktop -B build/tray -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$HOME/.local"
cmake --build build/tray --parallel 2
cmake --install build/tray

venv="${XDG_DATA_HOME:-$HOME/.local/share}/type-assist/venv"
launcher="$HOME/.local/bin/type-assist"
if [ -e "$launcher" ] && [ "$(readlink "$launcher" || true)" != "$venv/bin/type-assist" ]; then
    echo "An existing program occupies $launcher. Move it before installing." >&2
    exit 1
fi
if command -v uv >/dev/null; then
    uv venv --allow-existing --python python3 "$venv"
    uv pip install --python "$venv/bin/python" --reinstall-package type-assist .
else
    python3 -m venv "$venv"
    "$venv/bin/python" -m pip install .
fi

mkdir -p "$HOME/.local/bin"
ln -sfn "$venv/bin/type-assist" "$launcher"
"$launcher" device
"$launcher" download
"$launcher" device --warmup
scripts/install-desktop

activation=io.github.hirusha_adi.TypeAssist.Desktop.service
install -Dm644 "desktop/$activation" "${XDG_DATA_HOME:-$HOME/.local/share}/dbus-1/services/$activation"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
install -Dm644 systemd/type-assist.service "$units/type-assist.service"
install -Dm644 systemd/type-assist-tray.service "$units/type-assist-tray.service"
systemctl --user daemon-reload
busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ReloadConfig
systemctl --user enable type-assist.service type-assist-tray.service
systemctl --user restart type-assist.service type-assist-tray.service
echo "Type Assist is running. Open it from the application launcher or use the shortcut to dictate."
