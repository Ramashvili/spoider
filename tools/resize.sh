#!/bin/bash
# The window changing shape under both programs: short, tall, narrow, wide, and back again.
#
# The rows of air appear and disappear with the height, which is the change most likely to leave a
# row holding the last frame's text. Every screen is diffed; only the version line may differ.
cd "$(dirname "$0")/.." || exit 1

MAP=tests/corpus/maps/notes.spoider
for t in py rs; do tmux kill-session -t "$t" 2>/dev/null; done
tmux new-session -d -s py -x 120 -y 32 "cd $PWD && uv run spoider $MAP"
tmux new-session -d -s rs -x 120 -y 32 "cd $PWD && ./target/release/spoider $MAP"
sleep 4
step=0
for size in "100 24" "120 32" "80 20" "120 32" "60 12" "120 32" "140 40"; do
  set -- $size
  for t in py rs; do tmux resize-window -t "$t" -x "$1" -y "$2"; done
  sleep 1.2
  step=$((step + 1))
  for t in py rs; do
    tmux capture-pane -p -t "$t" > "/tmp/spoider-resize-${t}_$step.txt"
  done
  n=$(diff "/tmp/spoider-resize-py_$step.txt" "/tmp/spoider-resize-rs_$step.txt" \
        | grep -v "spoider 1\.0\.0\|spoider 0\.7\." | grep -c '^[<>]')
  echo "step $step ($1x$2): $n differing lines"
done
