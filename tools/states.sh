#!/bin/bash
# Every state change that could leave something behind: open it, close it, resize under it.
#
# Both programs are driven with the same keys in tmux, at the same size, and every screen is
# diffed. The only line that may differ is the version in the corner.
cd "$(dirname "$0")/.." || exit 1

#: A map with a stack: a corpus fixture, with some of its cells moved onto the cut stack, so the
#: panel has entries without any fixture carrying a stack of its own.
MAP=/tmp/spoider-states.spoider
python3 - "$MAP" <<'PY'
import json, sys
source = "tests/corpus/maps/notes.spoider"
map_ = json.load(open(source))
root = map_.get("root", map_)
children = root.get("children") or []
root["cut"] = (root.get("cut") or []) + children[:4]
root["children"] = children[4:]
json.dump(map_, open(sys.argv[1], "w"), ensure_ascii=False)
PY

for t in py rs; do tmux kill-session -t "$t" 2>/dev/null; done
tmux new-session -d -s py -x 120 -y 32 "cd $PWD && uv run spoider $MAP"
tmux new-session -d -s rs -x 120 -y 32 "cd $PWD && ./target/release/spoider $MAP"
sleep 4

say() { for t in py rs; do tmux send-keys -t "$t" "$@"; done; sleep 0.55; }

# how many lines, over the whole run, the two programs differ by
differing=0

check() {
  step=$1
  note=${2:-}
  for t in py rs; do tmux capture-pane -p -t "$t" > "/tmp/spoider-state-${t}_$step.txt"; done
  n=$(diff "/tmp/spoider-state-py_$step.txt" "/tmp/spoider-state-rs_$step.txt" \
        | grep -v "spoider 1\.0\.0\|spoider 0\.7\." | grep -c '^[<>]')
  if [ -n "$note" ]; then
    echo "$step: $n differing lines ($note)"
  else
    echo "$step: $n differing lines"
  fi
  # a difference is a difference: the sweep says so with its exit status, or a run that found one
  # would end as a run that found nothing
  differing=$((differing + n))
}

say c; check "01-notice"                       # a notice over the map
sleep 3; check "02-notice-gone"                # it expires on both
say p; check "03-panel"
say Escape; check "04-panel-gone"
say F1; check "05-page"
say Escape; check "06-page-gone"
say comma; check "07-box"
say comma; check "08-box-gone"
say e; say Escape; check "09-edit-gone"
say C-f; say a; say a; check "10-find" "no corner during a prompt"
say Escape; check "11-find-gone"
say w; check "12-mark"
say w; say w; say w; say w; say w; say w; say w; say w; say w; check "13-marks-around"
say Tab; say Z; say Escape; check "14-child"
say C-z; check "15-undo"
for t in py rs; do tmux resize-window -t "$t" -x 90 -y 22; done; sleep 1.1; check "16-shrunk"
for t in py rs; do tmux resize-window -t "$t" -x 120 -y 32; done; sleep 1.1; check "17-grown"
say F1; for t in py rs; do tmux resize-window -t "$t" -x 70 -y 20; done; sleep 1.1; check "18-page-narrow"
for t in py rs; do tmux resize-window -t "$t" -x 120 -y 32; done; sleep 1.1; check "19-page-grown"
say Escape; check "20-page-closed"
say p; check "21-panel-again"
for t in py rs; do tmux resize-window -t "$t" -x 84 -y 16; done; sleep 1.1; check "22-panel-shrunk"
for t in py rs; do tmux resize-window -t "$t" -x 120 -y 32; done; sleep 1.1; check "23-panel-grown"
say Escape; check "24-panel-closed"
# a prompt, at three widths: the bar names the same keys wherever it has to wrap
say C-f; say s; say p; check "25-search-prompt" "no corner during a prompt"
for t in py rs; do tmux resize-window -t "$t" -x 70 -y 20; done; sleep 1.1; check "26-search-narrow" "no corner during a prompt"
for t in py rs; do tmux resize-window -t "$t" -x 140 -y 26; done; sleep 1.1; check "27-search-wide" "no corner during a prompt"
say Escape; check "28-search-gone"
# the question about unsaved work, and its answers
say Tab; say Q; check "29-ask" "no corner during a prompt"
for t in py rs; do tmux resize-window -t "$t" -x 80 -y 18; done; sleep 1.1; check "30-ask-narrow" "no corner during a prompt"
for t in py rs; do tmux resize-window -t "$t" -x 120 -y 32; done; sleep 1.1; check "31-ask-wide" "no corner during a prompt"
say Escape; check "32-ask-gone"

# the run ends by saying whether it found anything, and its exit status says the same
echo "total: $differing differing lines"
[ "$differing" -eq 0 ]
