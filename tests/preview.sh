#!/bin/bash
# Run from the checkout with Rex 1.1 preview and Python on PATH.
set -euo pipefail
unset REX_BLOCK REX_SERVER REX_CLIENT
temp=$(mktemp -d /tmp/rex-preview.XXXXXXXX)
export PATH="$PWD:$PATH"
cp plugin.lua "$temp/init.lua"
cp elide_board.lua "$temp/"
mkdir "$temp/sample"
touch "$temp/sample/"{elide.pkl,alpha.py,beta.ts}
rex server run --config "$temp/init.lua" --listen "unix://$temp/rex.sock" --state-dir "$temp" >"$temp/log" 2>&1 &
pid=$!
cleanup() {
  kill "$pid" 2>/dev/null || true
  wait "$pid" || true
  rm -r "$temp"
}
trap cleanup EXIT
client() { rex -S "unix://$temp/rex.sock" --autostart=false "$@"; }
for _ in {1..60}; do
  if client block types 2>/dev/null | grep -q dev.elide.workspace; then break; fi
  sleep .1
done
session=$(client new Preview -c "$temp/sample")
sleep .5
client "do" -s "$session" elide_board
blocks() { client block ls -s "$session" --json; }
sleep .7
board=$(blocks | python3 -c 'import sys,json; print(next(x["block_id"] for x in json.load(sys.stdin)["blocks"] if x["flavor"]=="dev.elide.workspace"))')
expect_text() {
  for _ in {1..40}; do
    if client capture -b "$board" --trim | grep -F "$1"; then return; fi
    sleep .15
  done
  client capture -b "$board" --trim
  exit 1
}
client send -b "$board" h
expect_text "Project tests"
client send -b "$board" f
expect_text alpha.py
for key in / b e t a; do client send -b "$board" "$key"; done
expect_text 'beta_'
client send-key -b "$board" Enter
expect_text '› beta.ts'
client send-key -b "$board" Enter
sleep .7
blocks | python3 -c 'import sys,json; assert len(json.load(sys.stdin)["blocks"])==3'
