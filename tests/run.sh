#!/bin/sh
# Every test class builds its own repo, so they run side by side.
cd "$(dirname "$0")" || exit 1
pids=""
for c in $(sed -n 's/^class \([A-Z][A-Za-z]*\)(Base):.*/\1/p' test_konstruct.py); do
  python3 -m unittest "test_konstruct.$c" & pids="$pids $!"
done
status=0
for p in $pids; do wait "$p" || status=1; done
exit $status
