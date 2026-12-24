#!/bin/sh
# Stemrack installer for macOS and Linux. In a terminal:
#   curl -fsSL https://github.com/ckrickie/stemrack/raw/release/install.sh | sh
# Puts the program into ~/stemrack, with its own Python 3.12, PyTorch and the sound models' code, and an icon next to your other apps.
# Run it again to repair everything. Songs and settings live in ~/Library/Application Support/Stemrack (macOS) or
# ~/.local/share/stemrack (Linux) and stay. No administrator rights, no git.
#
# Options, after "sh -s --":  --no-start   only install       --no-models   do not download the sound models now
#                             --torch X    auto, cpu, cu126, cu130, rocm7.1 ...

say() { printf '\n\033[36m%s\033[0m\n' "$*"; }
stop() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- can this computer run it?
check_computer() {
    SYSTEM=$(uname -s)
    command -v curl > /dev/null || stop 'This needs curl. Install it with your package manager and run the line again.'
    case $SYSTEM in
    Darwin)
        [ "$(sysctl -n hw.optional.arm64 2> /dev/null)" = 1 ] || stop 'Stemrack needs a Mac with an Apple chip (M1 or newer), because PyTorch no longer runs on Intel Macs.
The version in the browser works on yours: https://studioludwig.de/stemrack/web'
        [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || stop 'Stemrack needs macOS 14 or newer. The version in the browser works on yours: https://studioludwig.de/stemrack/web'
        ;;
    Linux)
        case $(uname -m) in
        x86_64 | aarch64) ;;
        *) stop "There is no PyTorch for this processor ($(uname -m)). Try the version in the browser: https://studioludwig.de/stemrack/web" ;;
        esac
        ;;
    *) stop 'This is the installer for macOS and Linux. For Windows, take the line from https://github.com/ckrickie/stemrack' ;;
    esac
}

# ---------------------------------------------------------------- the program itself
is_open() { curl -fs -m 2 http://127.0.0.1:47630/api/ping > /dev/null 2>&1; }

close_program() {
    is_open || return 0
    echo 'Closing Stemrack...'
    curl -fs -m 5 -X POST http://127.0.0.1:47630/api/quit > /dev/null 2>&1
    for _ in 1 2 3 4 5 6 7 8 9 10; do is_open || break; sleep 1; done
    is_open && stop 'Stemrack is still open. Close it, then run the line again.'
    sleep 2
}

get_program() {
    say "Installing Stemrack in $DIR"
    close_program
    if [ -d "$DIR/.git" ]; then
        echo 'This folder is a git checkout, so git brings it up to date.'
        git -C "$DIR" pull --ff-only || echo 'That did not work, so it stays as it is.'
        return
    fi
    TMP=$(mktemp -d) || stop 'Could not make a temporary folder.'
    curl -fsSL "$SITE/archive/refs/heads/release.tar.gz" -o "$TMP/stemrack.tar.gz" && mkdir "$TMP/new" && tar -xzf "$TMP/stemrack.tar.gz" -C "$TMP/new" --strip-components 1 && [ -f "$TMP/new/stemrack/app.py" ] || {
        rm -rf "$TMP"
        stop 'The program could not be downloaded from GitHub. Check your connection and run the line again.'
    }
    COMMIT=$(gzip -dc "$TMP/stemrack.tar.gz" 2> /dev/null | head -c 2048 | LC_ALL=C tr -c '0-9a-z=' '\n' | sed -n 's/^.*comment=\([0-9a-f]\{40\}\)$/\1/p' | head -n 1)      # GitHub writes it into the file
    mkdir -p "$DIR" || stop "Could not create $DIR"
    [ -f "$DIR/stemrack/app.py" ] && rm -rf "$DIR/stemrack"                 # files the new version no longer has
    cp -R "$TMP/new/." "$DIR/" || stop "Could not write to $DIR"
    DAY=$(tar -tvzf "$TMP/stemrack.tar.gz" 2> /dev/null | sed -n 's/.*\([0-9]\{4\}-[0-9][0-9]-[0-9][0-9]\).*/\1/p' | head -n 1)
    [ -n "$COMMIT" ] && printf '{"commit": "%s", "date": "%s"}' "$COMMIT" "${DAY:-$(date +%Y-%m-%d)}" > "$DIR/.version"
    rm -rf "$TMP"
}

# ---------------------------------------------------------------- Python and packages
get_python() {
    [ -x .venv/bin/python ] && .venv/bin/python -c '' 2> /dev/null && return
    rm -rf .venv
    UV=$(command -v uv || ls "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" /opt/homebrew/bin/uv 2> /dev/null | head -n 1)
    if [ -z "$UV" ]; then
        say 'Getting uv (sets up Python)...'
        curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$DIR/.uv" sh > /dev/null 2>&1      # stays in this folder and changes nothing else
        UV=$DIR/.uv/uv
        [ -x "$UV" ] || stop 'uv could not be downloaded. Install it by hand, https://docs.astral.sh/uv, and run the line again.'
    fi
    say 'Creating the Python 3.12 environment...'
    "$UV" venv .venv --python 3.12 --managed-python || stop 'Could not create the Python environment.'
    "$UV" pip install --python "$PY" --quiet uv || stop 'Could not prepare the Python environment.'
    rm -rf "$DIR/.uv"
}

# PyTorch comes in one build per CUDA version, so try the newest that fits, then the one for older cards, then the processor.
get_packages() {
    if [ "$TORCH" != auto ]; then BUILDS=$TORCH
    elif [ "$SYSTEM" = Linux ] && command -v nvidia-smi > /dev/null && nvidia-smi > /dev/null 2>&1; then BUILDS='auto cu126 cpu'
    elif [ "$SYSTEM" = Darwin ]; then BUILDS=auto                            # one build for all, with the graphics part of the chip
    else BUILDS=cpu; fi
    DONE=
    for B in $BUILDS; do
        case $B in cu* | auto) [ "$SYSTEM" = Linux ] && SIZE=' The NVIDIA build is about 3 GB, so this can take a few minutes...' || SIZE= ;; *) SIZE= ;; esac
        say "Installing packages (PyTorch build: $B).$SIZE"
        if [ "$B" = "${BUILDS%% *}" ]; then set --; else set -- --reinstall-package torch --reinstall-package torchaudio --reinstall-package torchcodec; fi
        "$PY" -m uv pip install --python "$PY" -r requirements.txt "--torch-backend=$B" "$@" || { echo 'That build did not install.'; continue; }
        if [ "$B" = cpu ] || [ "$SYSTEM" = Darwin ]; then DONE=$B; break; fi
        "$PY" -c "import sys, torch; ok = torch.cuda.is_available(); x = torch.ones(64, 64, device='cuda') if ok else None; sys.exit(0 if ok and float((x @ x).sum()) == 262144.0 else 3)" && { DONE=$B; break; }
        echo 'This build does not work with your graphics card or driver.'
    done
    [ -n "$DONE" ] || stop 'No PyTorch build could be installed. Run the line again, or with --torch cpu.'
    echo "$DONE" > .venv/torch-build.txt
    cp requirements.txt .venv/requirements.txt                              # what is installed, for the updates
    rm -rf .uv-cache
}

# Desktops have what the window needs, small systems may not. Stemrack then opens in the browser, which works as well.
check_window() {
    [ "$SYSTEM" = Linux ] || return 0
    MISSING=$("$PY" -m stemrack.winui 2> /dev/null)
    [ -z "$MISSING" ] && return 0
    say "The window needs system packages that are not here ($MISSING). Until you install them, Stemrack opens in your browser."
    if command -v apt-get > /dev/null; then echo 'On this system:  sudo apt install libegl1 libgl1 libgbm1 libnss3 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxkbfile1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xfixes0 libxcb-xkb1 libxfixes3 libdbus-1-3 libfontconfig1'
    elif command -v dnf > /dev/null; then echo 'On this system:  sudo dnf install mesa-libEGL mesa-libgbm nss libXcomposite libXdamage libXrandr libXtst libxkbfile libxkbcommon-x11 xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil'
    elif command -v pacman > /dev/null; then echo 'On this system:  sudo pacman -S --needed libglvnd mesa nss libxcomposite libxdamage libxrandr libxtst libxkbfile libxkbcommon-x11 xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil'; fi
}

# ---------------------------------------------------------------- next to the other apps
make_app() {                                                                # macOS
    APPS=/Applications
    [ -w "$APPS" ] || { APPS=$HOME/Applications; mkdir -p "$APPS"; }
    APP=$APPS/Stemrack.app
    rm -rf "$APP" "$HOME/Applications/Stemrack.app"
    mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
    cp stemrack/web/icon.icns "$APP/Contents/Resources/icon.icns"
    cat > "$APP/Contents/Info.plist" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Stemrack</string>
<key>CFBundleDisplayName</key><string>Stemrack</string>
<key>CFBundleIdentifier</key><string>de.studioludwig.stemrack</string>
<key>CFBundleExecutable</key><string>Stemrack</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>LSArchitecturePriority</key><array><string>arm64</string></array>
<key>LSApplicationCategoryType</key><string>public.app-category.music</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
    cat > "$APP/Contents/MacOS/Stemrack" << EOF
#!/bin/sh
export STEMRACK_APP="$APP"
cd "$DIR" && exec .venv/bin/python stemrack.pyw "\$@" > /dev/null 2>&1
EOF
    chmod +x "$APP/Contents/MacOS/Stemrack"
    touch "$APP"
    WHERE="Stemrack is in your Applications folder."
}

make_menu_entry() {                                                         # Linux
    DATA=${XDG_DATA_HOME:-$HOME/.local/share}
    mkdir -p "$DATA/applications" "$DATA/icons/hicolor/256x256/apps" "$HOME/.local/bin"
    cp stemrack/web/icon.png "$DATA/icons/hicolor/256x256/apps/stemrack.png"
    cat > "$HOME/.local/bin/stemrack" << EOF
#!/bin/sh
cd "$DIR" && exec .venv/bin/python stemrack.pyw "\$@"
EOF
    chmod +x "$HOME/.local/bin/stemrack"
    cat > "$DATA/applications/stemrack.desktop" << EOF
[Desktop Entry]
Type=Application
Name=Stemrack
GenericName=Stem splitter
Comment=Split songs into stems
Exec="$HOME/.local/bin/stemrack"
Icon=stemrack
Terminal=false
Categories=AudioVideo;Audio;Music;
Keywords=stem;stems;splitter;karaoke;vocals;instrumental;midi;
StartupWMClass=stemrack
EOF
    command -v update-desktop-database > /dev/null && update-desktop-database -q "$DATA/applications" 2> /dev/null
    WHERE="Stemrack is in your app menu."
}

start_program() {
    if [ "$SYSTEM" = Darwin ]; then open "$APP"; return; fi
    [ -n "$DISPLAY$WAYLAND_DISPLAY" ] || return 0
    if command -v setsid > /dev/null; then setsid "$HOME/.local/bin/stemrack" > /dev/null 2>&1 < /dev/null &
    else nohup "$HOME/.local/bin/stemrack" > /dev/null 2>&1 < /dev/null & fi
}

# ---------------------------------------------------------------- everything in here, so that a download that breaks off halfway does nothing
main() {
    START=yes MODELS=yes TORCH=auto
    while [ $# -gt 0 ]; do
        case $1 in
        --no-start) START=no ;;
        --no-models) MODELS=no ;;
        --torch) TORCH=${2:?--torch needs a build, like cpu}; shift ;;
        *) stop "There is no option $1" ;;
        esac
        shift
    done
    SITE=${STEMRACK_SOURCE:-https://github.com/ckrickie/stemrack}
    check_computer
    if [ "${0##*/}" = install.sh ] && [ -f "$(dirname "$0")/stemrack/app.py" ]; then      # run as a file: sets up the folder it is in
        DIR=$(dirname "$0")
        close_program
    else
        DIR=${STEMRACK_DIR:-$HOME/stemrack}
        get_program
    fi
    cd "$DIR" || stop "Could not open $DIR"
    DIR=$(pwd)
    PY=$DIR/.venv/bin/python
    export UV_CACHE_DIR="$DIR/.uv-cache"                                    # downloads: kept when something fails, so the next try continues
    get_python
    get_packages
    check_window
    if [ $MODELS = yes ]; then
        say 'Downloading the sound models (once)...'
        "$PY" -m stemrack.worker --fetch-models || echo 'Not all models are here yet. Stemrack downloads the rest with the first song.'
    fi
    if [ "$SYSTEM" = Darwin ]; then make_app; else make_menu_entry; fi
    say "Installed. $WHERE"
    if [ $START = yes ]; then start_program; fi
}

main "$@"
