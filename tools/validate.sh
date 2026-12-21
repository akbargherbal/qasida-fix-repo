#!/usr/bin/env bash
# Run full validation from the repository root.
set -euo pipefail

python3 tools/build_score.py
python3 tools/make_tagged.py

{
  echo "## check_score.py --old --lyrics --max-seconds 300"
  python3 tools/check_score.py score/new.abc \
    --old source/old.abc \
    --lyrics lyrics/tagged.txt \
    --max-seconds 300
  echo
  echo "## abc2midi"
  abc2midi score/new.abc -o /tmp/qasida-new.mid
} | tee reports/validation.txt
