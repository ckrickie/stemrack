#!/bin/bash
# The real window on macOS and Linux, from the folder install.sh made. First start: the page plays a song and reports what works in it.
# Second start: the way people start it, from the app or the menu entry. Third start: a newer version is out (tests/fakehub.py makes one),
# which has to install itself before the window opens. Fourth start: nothing new, no delay. Needs the song that tests/endtoend.py splits.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p shots
API=http://127.0.0.1:47630/api
PY=$PWD/.venv/bin/python
STEMRACK_HOME=$(ls -d "$PWD"/e2e/home*)
export STEMRACK_HOME
MAC=; [ "$(uname -s)" = Darwin ] && MAC=yes

picture() { if [ $MAC ]; then screencapture -x "shots/$1.png"; else import -window root "shots/$1.png"; fi; }
fail() { picture failed; echo "WRONG $*"; tail -n 40 "$STEMRACK_HOME"/*.log; exit 1; }
ask() { "$PY" -c "import json,sys; s=json.load(sys.stdin); print($1)" 2> /dev/null; }
until_true() { local n=$1; shift; for _ in $(seq 1 $((n * 5))); do "$@" && return 0; sleep 0.2; done; return 1; }
open_now() { [ "$(curl -fs -m 2 $API/state | ask 's["native"]')" = True ]; }
version_is() { [ "$(curl -fs -m 2 $API/state | ask 's["version"]')" = "$1" ]; }
nothing_runs() { ! pgrep -f 'stemrack.pyw|stemrack.updates' > /dev/null; }
seconds() { "$PY" -c 'import time; print(time.time())'; }
since() { "$PY" -c "import time; print(f'{time.time() - $1:.1f} s')"; }
start() {                                                # like a double click
    if [ $MAC ]; then open -n --env "STEMRACK_HOME=$STEMRACK_HOME" --env "STEMRACK_SOURCE=${STEMRACK_SOURCE:-}" /Applications/Stemrack.app --args "$@"
    else (eval "$(sed -n 's/^Exec=//p' "${XDG_DATA_HOME:-$HOME/.local/share}/applications/stemrack.desktop")" "$@" > shots/window.log 2>&1 &); fi
}

# --- first start
start --selftest "$PWD/shots/report.json"
until_true 120 test -s shots/report.json || fail 'The page never reported back.'
sleep 1
picture window
cat shots/report.json; echo
"$PY" - << 'EOF' || fail 'Not everything in the page works.'
import json
r = json.load(open("shots/report.json", encoding="utf-8"))
assert r["native"], "It ran in a browser, not in its own window."
assert not r["errors"], f"Errors in the page: {r['errors']}"
assert r["time"] > 1, f"Playback did not move (at {r['time']} s)."
EOF
until_true 30 nothing_runs || fail 'The program did not close.'
echo 'ok    window, playback and closing by the program'

# --- second start
T=$(seconds)
start
until_true 60 open_now || fail 'No window on the normal start.'
echo "ok    open after $(since "$T")"
[ $MAC ] && { lsappinfo list | grep -A 4 '"Stemrack"' || fail 'The Mac does not know it as Stemrack.'; }
sleep 4
picture open
cp "$(ls "$STEMRACK_HOME"/songs/*/source.mp3 | head -n 1)" 'shots/Another song.mp3'
ID=$(curl -fs -F 'file=@shots/Another song.mp3' $API/import/file | ask 's["id"]')
[ -n "$ID" ] || fail 'A song could not be added.'
sleep 3
curl -fs -X POST "$API/songs/$ID/cancel" > /dev/null
idle() { [ "$(curl -fs $API/state | ask 'sum(j["state"] == "running" for j in s["jobs"])')" = 0 ]; }
until_true 20 idle || fail 'Cancel does not stop the work.'
echo 'ok    a song can be added, and cancel stops the work'
start                                                    # started twice
sleep 4
[ "$(pgrep -f stemrack.pyw | wc -l)" -eq 1 ] || fail 'A second start does not bring up the first window.'
echo 'ok    a second start shows the first window'
curl -fs -X POST $API/quit > /dev/null
until_true 30 nothing_runs || fail 'Something keeps running after closing.'

# --- third start
[ -n "${STEMRACK_SOURCE:-}" ] || exit 0
COMMIT=$(curl -fs "${STEMRACK_SOURCE%/ckrickie/*}/next?version=9.9.9&package=toolz")
T=$(seconds)
start
until_true 40 pgrep -f stemrack.updates > /dev/null || fail 'The update did not start.'
sleep 0.8
picture updating
until_true 180 version_is 9.9.9 || fail 'The new version did not start.'
until_true 30 open_now || fail 'The new version has no window.'
TOOK=$(since "$T")
sleep 3
picture updated
cat "$STEMRACK_HOME/update.log"
[ "$(curl -fs $API/state | ask 's["update"]["news"]["done"]["to"]')" = "$COMMIT" ] && [ -f stemrack/new_file.py ] || fail 'Not what was released.'
"$PY" -c 'import toolz' || fail 'The package the new version needs is missing.'
[ $MAC ] && { lsappinfo list | grep -q '"Stemrack"' || fail 'After the update the Mac does not know it as Stemrack.'; }
echo "ok    updates itself at the start: version 9.9.9 with its new package open after $TOOK"
curl -fs -X POST $API/quit > /dev/null
until_true 30 nothing_runs || fail 'Something keeps running after closing.'

# --- fourth start
T=$(seconds)
start
until_true 40 open_now && version_is 9.9.9 || fail 'It does not start again.'
echo "ok    the next start has nothing to install and is open after $(since "$T")"
curl -fs -X POST $API/quit > /dev/null
until_true 30 nothing_runs || fail 'It does not quit when the installer asks.'
echo 'ok    quits when the installer asks'
