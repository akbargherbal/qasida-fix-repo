#!/usr/bin/env bash
# Run full validation from the repository root.
set -euo pipefail

python3 tools/build_score.py
python3 tools/make_tagged.py

# Target duration for this song; override for another requirement, e.g. MAX_SECONDS=210 or 360.
MAX_SECONDS="${MAX_SECONDS:-300}"

{
  echo "## check_score.py --old --lyrics --max-seconds $MAX_SECONDS"
  python3 scripts/check_score.py score/new.abc \
    --old source/old.abc \
    --lyrics lyrics/tagged.txt \
    --max-seconds "$MAX_SECONDS"
  echo
  echo "## abc2midi"
  abc2midi score/new.abc -o /tmp/qasida-new.mid
} | tee reports/validation.txt
