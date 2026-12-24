#!/bin/sh
# Every test builds its own repo, so they run side by side.
cd "$(dirname "$0")" || exit 1
awk '/^class / {split($2, c, "("); k = c[1]} /^    def test_/ {split($2, m, "("); f = FILENAME; sub(/\.py$/, "", f); print f "." k "." m[1]}' test_*.py |
  xargs -P 8 -n 1 sh -c 'if o=$(python3 -m unittest "$1" 2>&1); then echo "ok   $1"; else echo "FAIL $1
$o"; exit 1; fi' _
