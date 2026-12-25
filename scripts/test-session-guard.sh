#!/bin/sh
# power/nexa-session-guard: which graphics level each start gets after
# crashes, black screens and good starts. Runs anywhere (no display).
set -u
g=$(cd "$(dirname "$0")/.." && pwd)/power/nexa-session-guard
HOME=$(mktemp -d); XDG_RUNTIME_DIR=$HOME; export HOME XDG_RUNTIME_DIR NEXA_GUARD_WAIT=0
mkdir -p "$HOME/bin"; printf '#!/bin/sh\necho "$*" >> "$HOME/notes"\n' > "$HOME/bin/notify-send"
printf '#!/bin/sh\nexit 1\n' > "$HOME/bin/pgrep"; chmod +x "$HOME"/bin/*; PATH=$HOME/bin:$PATH
c=$HOME/.cache/nexa fails=0
is() { if [ "$2" = "$3" ]; then echo "PASS $1"; else echo "FAIL $1 [$2, not $3]"; fails=$((fails + 1)); fi; }
b() { "$g" begin "${1:-card A}" 2>/dev/null; }
is "the first start: full effects" "$(b)" 0
"$g" watch; is "got past the lock screen: full again" "$(b)" 0
is "never got past it once (power button at the lock screen): still full" "$(b)" 0
is "...twice in a row (black screen): simpler" "$(b)" 1
is "...one more doesn't change it" "$(b)" 1
is "...two more: Sway" "$(b)" 2
is "...and it stays at Sway" "$(b)" 2
is "a new NexaOS, driver or Hyprland tries again" "$(b 'card B')" 0
echo log > "$HOME/.cache/nexa-hyprland.log"
"$g" ended 134 3 2>/dev/null; is "a crash at the start: simpler" "$(b 'card B')" 1
is "...and it comes back locked" "$(ls "$HOME" | grep -c nexa-logged-out)" 1
is "the crash's log is kept" "$(cat "$c"/desktop-crashes/*/nexa-hyprland.log)" log
"$g" watch; is "the person is told once" "$(grep -c 'Simpler graphics' "$HOME/notes")" 1
b 'card B' >/dev/null; "$g" watch; is "...only once" "$(grep -c 'Simpler graphics' "$HOME/notes")" 1
is "simpler graphics that work are kept" "$(b 'card B')" 1
is "why it stepped down is kept" "$(sed 's/ (.*//' "$c/desktop-why")" "Hyprland ended with status 134 after 3 s"
"$g" retry; is "the person asks to try again: full, with nothing left of why" "$(b 'card B') $(ls "$c" | grep -c why)" "0 0"
b C >/dev/null; "$g" watch; "$g" ended 139 4000 2>/dev/null; is "a crash after an hour: just starts again" "$(b C)" 0
"$g" watch; "$g" ended 139 60 2>/dev/null; is "a crash soon after the lock screen: simpler" "$(b C)" 1
b D >/dev/null; "$g" ended 0 5; is "logging out isn't a failure" "$(b D)" 0
"$g" watch; b D >/dev/null; "$g" watch; rm -f "$HOME/nexa-logged-out"; "$g" ended 143 50; is "shutting down isn't a failure" "$(b D)" 0
"$g" watch; b E >/dev/null; echo v1 > "$c/desktop-plugins"; "$g" ended 139 5 2>/dev/null
is "a crash with plugins loaded: only the plugins go" "$(b E) $(cat "$c/desktop-plugins-failed")" "0 v1"
# Locked, but with no lock screen: nexa-lock puts one up; then it is unlocked.
export NEXA_GUARD_STEP=0
printf '#!/bin/sh\n[ -f "$HOME/unlocked" ] && echo false || echo true\n' > "$HOME/bin/hyprctl"
printf '#!/bin/sh\necho x >> "$HOME/relocked"; : > "$HOME/unlocked"\n' > "$HOME/bin/nexa-lock"; chmod +x "$HOME"/bin/*
b F >/dev/null; timeout 10 "$g" watch; is "locked with no lock screen: one is put up" "$(wc -l < "$HOME/relocked") $(ls "$c" | grep -c starting)" "1 0"
rm -rf "$HOME"; echo "$fails failure(s)"; [ $fails = 0 ]
