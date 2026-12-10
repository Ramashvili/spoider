#!/bin/bash
# Every prompt's line, word for word, against the old program: the question, what it offers, and
# the keys the bar names under it. A prompt's words are what a reader acts on, so they are the
# reference's words exactly — including the trailing space a label carries and the saved set the
# marks prompt is submitted with.
cd "$(dirname "$0")/.." || exit 1
MAP=/tmp/two.spoider

run() {
  local arg="${1-$MAP}"
  for t in py rs; do tmux kill-session -t "$t" 2>/dev/null; done
  for t in py rs; do
    cmd="uv run spoider"
    [ "$t" = rs ] && cmd="./target/release/spoider"
    tmux new-session -d -s "$t" -x 90 -y 18 "cd $PWD && $cmd $arg"
  done
  sleep 3.4
}

both() { for t in py rs; do tmux send-keys -t "$t" "$@"; done; sleep 0.5; }

line() {
  for t in py rs; do
    said=$(tmux capture-pane -p -t "$t" | sed -n '15,18p' | sed 's/ *$//' | grep -v '^$' | head -2 | tr '\n' '|')
    echo "  $t: $said"
  done
}

echo "== search"
# a query typed in: the label's trailing space only shows when an answer follows it
run; both C-f; both a; both a; line
echo "== marks"
run; both C-w; line
echo "== justify"
run; both C-j; line
echo "== write on a buffer with no file"
run ""; both C-s; line
echo "== quit with unsaved work"
run; both Tab; sleep 0.3; both Q; sleep 0.2; both Escape; sleep 0.3; both C-x; line
