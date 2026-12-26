#!/usr/bin/env bash
# Publicerar datagrenen: en commit per handelsdag (skanningar under dagen skriver över dagens commit).
set -e
cd "${MNC_DATA_DIR:-databranch}"
git add -A -- . ":(exclude)*.tmp"
if git diff --cached --quiet; then exit 0; fi
idag=$(TZ=America/New_York date +%F)
senaste=$(git log -1 --format=%s 2>/dev/null || echo "")
if [[ "$senaste" == "data $idag"* ]]; then
  git commit -q --amend -m "data $idag $(date -u +%H:%M)Z"
else
  git commit -q -m "data $idag $(date -u +%H:%M)Z"
fi
for i in 1 2 3; do git push -q -f origin HEAD:data && exit 0; sleep 5; done
exit 1
