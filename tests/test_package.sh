#!/bin/bash
# Run with the release archive and a real Rex CLI. Never reload the user's server.
set -euo pipefail
archive=${1:-dist/release/elide-rex-macos-arm64.tar.gz}
temp=$(mktemp -d)
trap 'rm -r "$temp"' EXIT
tar -xzf "$archive" -C "$temp"
app="$temp/elide-rex"
if [[ -x .dev/release/venv/bin/python ]]; then
  TEST_LAUNCHER="$app/elide-rex" .dev/release/venv/bin/python -m unittest discover -s tests -p test_gallery.py
fi
export HOME="$temp/clean home"
unset REX_SERVER REX_CONFIG XDG_DATA_HOME XDG_CONFIG_HOME REX_BLOCK REX_CLIENT
mkdir -p "$HOME/.config/rex" "$temp/bin"
ln -s "$(command -v rex)" "$temp/bin/rex"
export PATH="$temp/bin:/usr/bin:/bin"
config="$HOME/.config/rex/init.lua"
printf '%s' '-- user configuration' > "$config"
cp "$config" "$temp/original"
cli="$HOME/.local/bin/elide-rex"
"$app/elide-rex" setup --no-reload
"$cli" --version
rex config check "$config" | grep -E '^actions: 3[12]$'
"$cli" diagnostics < tests/fixtures/diagnostics/javac.txt | grep 'Bad.java'
"$cli" android --help >/dev/null
"$cli" ios --help >/dev/null
test "$("$app/dist/elide-rex-broker" protocol)" = 2
"$app/elide-rex" setup --no-reload
test "$(grep -c 'elide-rex managed actions' "$config")" = 1
cp "$config" "$temp/valid"
printf '\nnot valid lua\n' >> "$config"
cp "$config" "$temp/bad"
old=$(readlink "$HOME/.local/share/elide-rex/current")
if "$app/elide-rex" setup --no-reload > "$temp/output" 2>&1; then
  echo 'Expected invalid configuration to fail' >&2
  exit 1
fi
cmp "$config" "$temp/bad"
test "$old" = "$(readlink "$HOME/.local/share/elide-rex/current")"
cp "$temp/valid" "$config"
"$cli" uninstall --no-reload
cmp "$temp/original" "$config"
test ! -L "$cli"
test ! -f "$HOME/.config/rex/elide_actions.lua"
test ! -f "$HOME/.config/rex/elide_board.lua"
