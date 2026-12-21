#!/usr/bin/env bash
# Install the arabic-score-fixer skill into an OpenCode project.
#
# Usage:
#   bash install.sh --project DIR [--force]
#   bash install.sh --global  [--force]
#   bash install.sh --list
#
# --project DIR copies the runtime skill files into
# DIR/.opencode/skills/arabic-score-fixer/ and creates DIR when missing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ID="arabic-score-fixer"

ALLOWLIST=(
  SKILL.md
  PLAYBOOK.md
  scripts/check_score.py
  scripts/syllables.py
  references/diagnosis.md
)

usage() {
  cat <<'EOF'
Usage:
  bash install.sh --project DIR [--force]
  bash install.sh --global  [--force]
  bash install.sh --list

  --project DIR   Create DIR when missing, then install
                  DIR/.opencode/skills/arabic-score-fixer/
  --global        Install into ~/.config/opencode/skills/arabic-score-fixer/
  --force         Replace a non-empty destination
  --list          Print the skill files and copy nothing
EOF
}

project=""
global_mode=0
force=0
list_only=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --project)
      [ "$#" -ge 2 ] || { echo "install.sh: --project needs a directory" >&2; exit 2; }
      project="$2"
      shift 2
      ;;
    --global)
      global_mode=1
      shift
      ;;
    --force)
      force=1
      shift
      ;;
    --list)
      list_only=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "install.sh: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ "$list_only" -eq 1 ]; then
  printf '%s\n' "${ALLOWLIST[@]}"
  exit 0
fi

if [ -n "$project" ] && [ "$global_mode" -eq 1 ]; then
  echo "install.sh: choose --project or --global, not both" >&2
  exit 2
fi

if [ -n "$project" ]; then
  if [ -e "$project" ] && [ ! -d "$project" ]; then
    echo "install.sh: project is not a directory: $project" >&2
    exit 2
  fi
  if [ ! -d "$project" ]; then
    mkdir -p "$project"
    echo "Created $(cd "$project" && pwd)"
  fi
  project="$(cd "$project" && pwd)"
  if [ "$project" = "$SCRIPT_DIR" ]; then
    echo "install.sh: refusing to install into the source checkout: $project" >&2
    exit 2
  fi
  dest="$project/.opencode/skills/$SKILL_ID"
elif [ "$global_mode" -eq 1 ]; then
  dest="$HOME/.config/opencode/skills/$SKILL_ID"
else
  echo "install.sh: pass --project DIR or --global" >&2
  usage >&2
  exit 2
fi

if [ -d "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null || true)" ]; then
  if [ "$force" -ne 1 ]; then
    echo "install.sh: destination is not empty: $dest" >&2
    echo "install.sh: pass --force to replace it" >&2
    exit 1
  fi
  rm -rf "$dest"
fi

mkdir -p "$dest"
for rel in "${ALLOWLIST[@]}"; do
  src="$SCRIPT_DIR/$rel"
  if [ ! -f "$src" ]; then
    echo "install.sh: missing source file: $rel" >&2
    exit 1
  fi
  mkdir -p "$dest/$(dirname "$rel")"
  cp -p "$src" "$dest/$rel"
done

count="$(find "$dest" -type f | wc -l | tr -d ' ')"
echo "Installed $SKILL_ID"
echo "  destination: $dest"
echo "  skill ID: $SKILL_ID"
echo "  files: $count"
