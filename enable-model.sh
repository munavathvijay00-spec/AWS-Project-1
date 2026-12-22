#!/bin/bash
set -eu
cd "$(dirname "$0")"
.venv/bin/python -m pip install -r optional.txt
.venv/bin/python setup_model.py
PULSE_NLP=roberta .venv/bin/python -c 'import nlp; print(nlp.run(["Great support"]))'
.venv/bin/python - <<'PY'
from pathlib import Path
p=Path('.env')
lines=p.read_text().splitlines() if p.exists() else []
p.write_text('\n'.join([s for s in lines if s.partition('=')[0].strip()!='PULSE_NLP']+['PULSE_NLP=roberta','']))
p.chmod(0o600)
PY
