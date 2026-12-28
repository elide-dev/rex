#!/bin/bash
# Smoke-test an isolated server without installing the plugin in the user's config.
set -eu
dir=$(mktemp -d /tmp/elide-rex.XXXXXXXX)
# This smoke test asserts the terminal cell stream. Pixel frames are tested by test-graphics.
export ELIDE_REX_GRAPHICS=0
export PATH="$PWD:$PATH"
unset REX_BLOCK REX_CLIENT REX_SERVER
cp plugin.lua "$dir/init.lua"
cp elide_board.lua elide_serve.lua "$dir/"
rex server run --config "$dir/init.lua" --listen "unix://$dir/rex.sock" --state-dir "$dir" >"$dir/log" 2>&1 &
server=$!
cleanup() {
  kill "$server" 2>/dev/null || true
  wait "$server" || true
  rm -rf "$dir"
}
trap cleanup EXIT
isolated_rex() { rex -S "unix://$dir/rex.sock" --autostart=false "$@"; }
for attempt in {1..50}; do
  if isolated_rex ls >/dev/null 2>&1; then break; fi
  sleep .1
done
session=$(isolated_rex new Example -c "$PWD")
sleep 1
isolated_rex do -s "$session" elide_help
sleep 2
block=$(isolated_rex block ls -s "$session" --json | jq -r '.blocks[-1].block_id')
isolated_rex capture -b "$block" --trim | grep -F "Elide help"
if isolated_rex block types | grep -q dev.elide.workspace; then
  isolated_rex do -s "$session" elide_board
  sleep 1
  board=$(isolated_rex block ls -s "$session" --json | jq -r '.blocks[]|select(.flavor=="dev.elide.workspace")|.block_id')
  isolated_rex send -b "$board" j
  isolated_rex send-key -b "$board" Enter
  sleep 1
  isolated_rex capture -b "$board" --trim | grep -F "Coverage"
fi

# A real failure sends an Elide source URL with a line and a column.
project="$dir/sample"
mkdir "$project"
printf 'amends "elide:project.pkl"\nname = "sample"\n' > "$project/elide.pkl"
cat > "$project/calc.test.mjs" <<'JS'
import {test} from "node:test";
test("example",()=> {
  throw Error("expected failure");
});
JS
failure=$(isolated_rex new Failure -c "$project" --env "REX_SERVER=unix://$dir/rex.sock" --shell=none -- "$PWD/elide-rex" test --coverage)
tests=$(isolated_rex block ls -s "$failure" --json | jq -r '.blocks[0].block_id')
for attempt in {1..60}; do
  if isolated_rex capture -b "$tests" --trim | grep -q 'expected failure'; then break; fi
  sleep .1
done
isolated_rex capture -b "$tests" --trim | grep 'expected failure'
isolated_rex send-key -b "$tests" ctrl+o
for attempt in {1..40}; do
  pane=$(isolated_rex block ls -s "$failure" --json | jq -r --arg tests "$tests" '.blocks[] | select(.block_id != $tests) | .block_id')
  if [[ -n "$pane" ]] && isolated_rex capture -b "$pane" --trim | grep -q 'calc.test.mjs'; then break; fi
  sleep .1
done
if [[ -z "$pane" ]]; then
  isolated_rex capture -b "$tests" --trim
  exit 1
fi
isolated_rex capture -b "$pane" --trim | grep -E '3:[0-9]+ +calc.test.mjs'
isolated_rex capture -b "$pane" --trim | grep 'throw Error'

# Stable CLI fallback must filter and open the exact file in the inspector.
picker=$(isolated_rex new Files -c "$project" --shell=none -- "$PWD/elide-rex" browse files)
files=$(isolated_rex block ls -s "$picker" --json | jq -r '.blocks[0].block_id')
await_picker() {
  for _ in {1..50}; do
    if isolated_rex capture -b "$files" --trim | grep -F "$1"; then return; fi
    sleep .1
  done
  isolated_rex capture -b "$files" --trim
  exit 1
}
await_picker 'calc.test.mjs'
isolated_rex send -b "$files" /calc
isolated_rex send-key -b "$files" Enter
await_picker '1 match   page'
isolated_rex send-key -b "$files" Enter
await_picker '1:1  calc.test.mjs'

# Exercise the real JSON event stream and block lifecycle without sharing a port.
if isolated_rex block types | grep -q dev.elide.serve; then
  mkdir "$dir/public"
  echo "Elide demo" > "$dir/public/index.html"
  port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
  dashboard=$(isolated_rex block new -s "$session" dev.elide.serve "$(jq -nc --arg dir "$dir/public" --arg port "$port" '{dir:$dir,port:$port}')")
  base="http://127.0.0.1:$port"
  for attempt in {1..40}; do
    if curl -sf "$base/" | grep -q 'Elide demo'; then break; fi
    sleep .1
  done
  test "$(curl -s -o /dev/null -w '%{http_code}' "$base/missing")" = 404
  sleep .5
  isolated_rex send -b "$dashboard" k
  sleep .5
  isolated_rex capture -b "$dashboard" --trim | grep -E '→ +GET +/missing +404'
  navigate() {
    isolated_rex block call -b "$dashboard" navigation "$(jq -nc --arg op "$1" --arg client "${2:-one}" '{operation:$op,client:$client}')"
  }
  navigate request | jq -e '.owner=="pending"' >/dev/null
  navigate next | jq -e '.ok==false' >/dev/null
  isolated_rex send -b "$dashboard" a
  sleep .3
  navigate previous two | jq -e '.ok==false' >/dev/null
  navigate previous | jq -e '.ok and .owner=="agent"' >/dev/null
  isolated_rex send -b "$dashboard" j
  sleep .3
  navigate next | jq -e '.ok==false and .owner=="user"' >/dev/null
  isolated_rex send -b "$dashboard" s
  for attempt in {1..40}; do
    if isolated_rex capture -b "$dashboard" --trim | grep -q Stopped; then break; fi
    sleep .1
  done
  isolated_rex capture -b "$dashboard" --trim | grep Stopped
  isolated_rex send -b "$dashboard" r
  for attempt in {1..40}; do
    if curl -sf "$base/" | grep -q 'Elide demo'; then break; fi
    sleep .1
  done
  curl -sf "$base/" | grep 'Elide demo'
  isolated_rex block close "$dashboard"
  sleep .5
  if curl -s "$base/"; then exit 1; fi
fi
