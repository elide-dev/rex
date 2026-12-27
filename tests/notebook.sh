#!/bin/bash
# Optional integration test for an SDK with JavaScript and CEL as its first two evaluators.
set -euo pipefail
: "${ELIDE_REX_SDK:?Set ELIDE_REX_SDK to the absolute extracted SDK path}"
unset REX_SERVER REX_CLIENT REX_BLOCK
work=$(mktemp -d /tmp/rex-notebook.XXXXXX)
touch "$work/init.lua"
rex server run --config "$work/init.lua" --listen "unix://$work/sock" --state-dir "$work" >"$work/log" 2>&1 &
pid=$!
cleanup() {
  kill "$pid" 2>/dev/null || true
  wait "$pid" || true
  rm -r "$work"
}
trap cleanup EXIT
client() { rex -S "unix://$work/sock" --autostart=false "$@"; }
for _ in {1..60}; do
  if client ls >/dev/null 2>&1; then break; fi
  sleep .1
done
session=$(client new Notebook -c "$work" --env "ELIDE_REX_SDK=$ELIDE_REX_SDK" \
  --env "ELIDE_RUNTIME=${ELIDE_RUNTIME:-elide}" --env "ELIDE_REX_STATE=$work/broker" \
  --shell=none -- "${1:-$PWD/elide-rex}" notebook js)
block=$(client block ls -s "$session" --json | jq -r '.blocks[0].block_id')
expect_text() {
  for _ in {1..80}; do
    if client capture -b "$block" --trim | grep -E "$1"; then return; fi
    sleep .15
  done
  client capture -b "$block" --trim
  exit 1
}
evaluate() {
  client send -b "$block" "$1"
  client send-key -b "$block" Enter
}
expect_text 'Ready'
evaluate 'const item = { price: 42 }'
expect_text 'const item'
expect_text 'Ready'
evaluate 'item.price + 5'
expect_text '^ +47$'
client send-key -b "$block" ctrl+l
expect_text 'CEL +Expressions'
client send-key -b "$block" Down
expect_text '› CEL'
client send-key -b "$block" Enter
expect_text 'cel ❯'
evaluate 'item.price == 42'
expect_text '^ +true$'
