#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob
cd -- "$(dirname -- "$0")"

fail() { printf '%s\n' "$*" >&2; exit 1; }
stage() { printf '==> %s\n' "$*"; }

case "${1:-}" in
    --check|--no-launch|'') mode=${1:-install} ;;
    *) fail "Usage: ./install.sh [--check | --no-launch]" ;;
esac
(( $# <= 1 )) || fail "Usage: ./install.sh [--check | --no-launch]"
(( EUID != 0 )) || fail "Run Type Assist setup as your desktop user. It requests administrator access only for missing Arch packages."
[[ $(uname -m) == x86_64 ]] || fail "Type Assist requires an x86_64 computer."
[[ -r /etc/os-release ]] || fail "Type Assist requires Arch Linux or an Arch-based distribution."
# /etc/os-release is a distribution-provided shell assignment file.
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
    *' arch '*) ;;
    *) fail "Type Assist requires Arch Linux or an Arch-based distribution." ;;
esac
[[ -x /usr/bin/pacman ]] || fail "Arch's pacman package manager is unavailable."

desktop=${XDG_CURRENT_DESKTOP:-}
[[ :${desktop^^}: == *:KDE:* && ${XDG_SESSION_TYPE:-} == wayland && ${KDE_SESSION_VERSION:-6} == 6 ]] ||
    fail "Run Type Assist setup inside a KDE Plasma 6 Wayland session."
wayland_socket=${WAYLAND_DISPLAY:-}
[[ $wayland_socket == /* ]] || wayland_socket="${XDG_RUNTIME_DIR:-}/$wayland_socket"
[[ -n ${XDG_RUNTIME_DIR:-} && -S $wayland_socket ]] ||
    fail "The KDE Wayland session socket is unavailable. Start setup from your desktop."
systemctl --user show --property=Version --value >/dev/null 2>&1 &&
    busctl --user status org.kde.KWin >/dev/null 2>&1 ||
    fail "Cannot reach KWin and your systemd user session. Start setup from your KDE desktop."

data_dir=${XDG_DATA_HOME:-"$HOME/.local/share"}
config_dir=${XDG_CONFIG_HOME:-"$HOME/.config"}
[[ $data_dir == /* && $config_dir == /* ]] || fail "XDG_DATA_HOME and XDG_CONFIG_HOME must be absolute paths."
venv="$data_dir/type-assist/venv"
launcher="$HOME/.local/bin/type-assist"
tray="$HOME/.local/bin/type-assist-tray"
typer="$HOME/.local/lib/type-assist/kwin-type"
units="$config_dir/systemd/user"

check_destinations() {
    if [[ -e $launcher || -L $launcher ]]; then
        [[ -L $launcher && $(readlink -- "$launcher") == "$venv/bin/type-assist" ]] ||
            fail "An existing program occupies $launcher. Move it before installing Type Assist."
    fi
    if [[ -e $tray || -L $tray ]]; then
        [[ -f $tray && ! -L $tray ]] ||
            fail "An existing program occupies $tray. Move it before installing Type Assist."
        # Previous source installers installed the tray before creating the CLI
        # symlink. Recognize an interrupted installation without executing it.
        if ! { [[ -x $tray ]] && LC_ALL=C grep -aFq '/type-assist/control.sock' "$tray" &&
                LC_ALL=C grep -aFq 'Type Assist' "$tray"; }; then
            fail "An existing program occupies $tray. Move it before installing Type Assist."
        fi
    fi
    if [[ -e $venv || -L $venv ]]; then
        [[ -d $venv && -f $venv/pyvenv.cfg ]] ||
            fail "An existing directory or file occupies $venv and is not a Python virtual environment."
    fi
}
check_destinations

prebuilt=false
if [[ -d prebuilt ]]; then
    [[ -s prebuilt/type-assist-tray && -s prebuilt/kwin-type ]] ||
        fail "The installer is missing its native programs. Download the complete Type Assist installer again."
    wheels=(prebuilt/type_assist-*-py3-none-any.whl)
    (( ${#wheels[@]} == 1 )) && [[ -f ${wheels[0]} && -s ${wheels[0]} ]] ||
        fail "The installer must contain one Type Assist Python wheel. Download the complete installer again."
    prebuilt=true
elif [[ ! -f pyproject.toml || ! -f desktop/CMakeLists.txt || ! -f type_assist/__init__.py ]]; then
    fail "The Type Assist installer is incomplete. Extract the entire download before starting setup."
fi

# The user's standalone uv may be outside Plasma's PATH. Require the commands
# used below instead of requesting another copy from pacman.
find_uv() {
    local candidate
    for candidate in "$(command -v uv || true)" "$HOME/.local/bin/uv" /usr/bin/uv; do
        if [[ -x $candidate ]] && "$candidate" venv --allow-existing --help >/dev/null 2>&1 &&
            "$candidate" pip install --only-binary :all: --help >/dev/null 2>&1 &&
            { $prebuilt || "$candidate" build --wheel --out-dir . --python python3 --help >/dev/null 2>&1; }; then
            printf '%s\n' "$candidate"
            return
        fi
    done
}
uv_bin=$(find_uv)
packages=('python>=3.11' libpulse 'kwin>=6.8' 'libei>=1.6' 'dbus>=1.6' libxkbcommon
          vulkan-icd-loader qt6-svg kdbusaddons kstatusnotifieritem kwidgetsaddons
          kwindowsystem kservice kconfig)
if $prebuilt; then
    # The distributed tray links to QtCore's Qt_6.12 symbol.
    packages+=('qt6-base>=6.12')
else
    packages+=(qt6-base cmake make gcc)
    if ! command -v kwin-type >/dev/null && [[ ! -x $typer ]]; then
        packages+=(pkgconf)
    fi
fi
[[ -n $uv_bin ]] || packages+=('uv>=0.5')

# -T queries the installed database and accepts versioned virtual providers.
# Status 127 is pacman's documented unsatisfied-dependency result.
get_missing() {
    missing=()
    local output status=0
    output=$(/usr/bin/pacman -T "${packages[@]}") || status=$?
    if (( status == 127 )) && [[ -n $output ]]; then
        mapfile -t missing <<< "$output"
    elif (( status != 0 )); then
        fail "Cannot read the installed Arch package database (pacman exit $status)."
    fi
}
get_missing
if [[ $mode == --check ]]; then
    for dep in "${missing[@]}"; do printf '%s\n' "${dep%%[<>=]*}"; done
    exit 0
fi

exec 9>"$XDG_RUNTIME_DIR/type-assist-install.lock"
flock -n 9 || fail "Another Type Assist installation is running. Wait for it to finish."
check_destinations
get_missing
if (( ${#missing[@]} )); then
    stage "Installing missing Arch packages"
    if [[ -x /usr/bin/pkexec ]]; then
        /usr/bin/pkexec /usr/bin/pacman --needed -S --noconfirm -- "${missing[@]}" || {
            code=$?
            if (( code == 126 || code == 127 )); then
                printf 'Package installation was not authorized. Run setup again to retry.\n' >&2
            fi
            exit "$code"
        }
    elif [[ -t 0 ]] && command -v sudo >/dev/null; then
        sudo /usr/bin/pacman --needed -S -- "${missing[@]}"
    else
        fail "Administrator access is needed to install: ${missing[*]}. Run setup in a terminal with sudo or install a Plasma polkit agent."
    fi
    get_missing
    (( ${#missing[@]} == 0 )) || fail "Installed packages do not satisfy: ${missing[*]}."
    uv_bin=$(find_uv)
fi
[[ -n $uv_bin ]] || fail "The uv package is installed, but its executable is unavailable."

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
if $prebuilt; then
    native_tray=prebuilt/type-assist-tray
else
    stage "Building the KDE application"
    cmake -S desktop -B "$work/tray" -G "Unix Makefiles" -DCMAKE_BUILD_TYPE=Release
    cmake --build "$work/tray" --parallel 2
    native_tray="$work/tray/type-assist-tray"
fi

stage "Installing the Python runtime and speech engine"
# The WebRTC VAD ships ordinary CPython 3.11–3.14 Linux wheels. A future
# system Python should use a compatible uv-managed interpreter instead of a C build.
compatible_python() {
    [[ -x $1 ]] && "$1" -I -c 'import sys, sysconfig; sys.exit(not (
        sys.implementation.name == "cpython" and (3, 11) <= sys.version_info[:2] <= (3, 14)
        and not sysconfig.get_config_var("Py_GIL_DISABLED")))' >/dev/null 2>&1
}
if ! compatible_python "$venv/bin/python"; then
    interpreter=3.14
    if compatible_python /usr/bin/python3; then interpreter=/usr/bin/python3; fi
    "$uv_bin" venv --allow-existing --python "$interpreter" "$venv"
fi
if ! $prebuilt; then
    # setuptools writes metadata alongside its source, so build outside the checkout.
    mkdir -p "$work/project/type_assist"
    cp pyproject.toml "$work/project/"
    cp type_assist/*.py "$work/project/type_assist/"
    "$uv_bin" build --wheel --python "$venv/bin/python" --out-dir "$work/wheels" "$work/project"
    wheels=("$work"/wheels/type_assist-*-py3-none-any.whl)
fi
"$uv_bin" pip install --python "$venv/bin/python" --only-binary :all: \
    --reinstall-package type-assist "${wheels[0]}"

stage "Installing the desktop application and global shortcut"
install_executable() {
    local target=$2 staging
    mkdir -p -- "$(dirname -- "$target")"
    staging=$(mktemp -- "$target.XXXXXXXX")
    if install -m755 -- "$1" "$staging" && mv -fT -- "$staging" "$target"; then return; fi
    rm -f -- "$staging"
    return 1
}
mkdir -p "$(dirname "$launcher")"
ln -sfn -- "$venv/bin/type-assist" "$launcher"
install_executable "$native_tray" "$tray"
if $prebuilt; then install_executable prebuilt/kwin-type "$typer"; fi
scripts/install-desktop

stage "Starting the desktop services"
activation=io.github.hirusha_adi.TypeAssist.Desktop.service
install -Dm644 "desktop/$activation" "$data_dir/dbus-1/services/$activation"
install -Dm644 systemd/type-assist.service "$units/type-assist.service"
install -Dm644 systemd/type-assist-tray.service "$units/type-assist-tray.service"
systemctl --user daemon-reload
busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ReloadConfig
systemctl --user enable type-assist.service type-assist-tray.service
systemctl --user restart type-assist.service type-assist-tray.service
if [[ $mode != --no-launch ]]; then "$launcher"; fi
stage "Type Assist installed"
