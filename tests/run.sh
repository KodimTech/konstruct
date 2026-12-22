#!/bin/sh
# Every test builds its own repo, so they run side by side.
cd "$(dirname "$0")" || exit 1
awk '/^class .*\(Base\)/ {split($2, c, "("); k = c[1]} k && /^    def test_/ {split($2, m, "("); print "test_konstruct." k "." m[1]}' test_konstruct.py |
  xargs -P 8 -n 1 sh -c 'if o=$(python3 -m unittest "$1" 2>&1); then echo "ok   $1"; else echo "FAIL $1
$o"; exit 1; fi' _
