#!/bin/bash
set -eu
cd "$(dirname "$0")"
dest="${1:-$HOME/Downloads/PulseLens-V6}"
test -f "$dest/studio.py" && test -f "$dest/nlp.py" || { echo "Specify the existing PulseLens folder"; exit 1; }
backup=$(mktemp -d "$dest/previous-live.XXXXXX")
for f in studio.py main.py triage.py submit.html index.html studio.jsx studio.css studio.js theme.css test_app.py README.md; do
  test -s "$f"
  if test -f "$dest/$f"; then cp "$dest/$f" "$backup/"; fi
done
if test -f "$dest/pulse.sqlite3"; then
 "$dest/.venv/bin/python" - "$dest/pulse.sqlite3" "$backup/pulse.sqlite3" <<'PY'
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as src, sqlite3.connect(sys.argv[2]) as dest:
    src.backup(dest)
PY
fi
cp studio.py main.py triage.py submit.html index.html studio.jsx studio.css studio.js theme.css test_app.py README.md "$dest/"
echo "V9 installed. Backup in $backup"
