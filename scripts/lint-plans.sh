#!/usr/bin/env bash
# Plan directory hygiene — copy to repo scripts/ and run in CI.
# Usage: bash scripts/lint-plans.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLANS="${ROOT}/plans"
failed=0

warn() { echo "lint-plans: WARN: $*"; }
err() { echo "lint-plans: ERROR: $*"; failed=1; }

[[ -d "${PLANS}" ]] || { err "missing plans/ directory"; exit 1; }

# No duplicate: same basename in plans/ root and plans/completed/
if [[ -d "${PLANS}/completed" ]]; then
  for f in "${PLANS}"/*.md; do
    [[ -f "$f" ]] || continue
    base="$(basename "$f")"
    [[ "$base" == "README.md" || "$base" == "BACKLOG.md" ]] && continue
    if [[ -f "${PLANS}/completed/${base}" ]]; then
      err "plan exists in both plans/ and plans/completed/: ${base}"
    fi
  done
fi

# Active plans at root must have Status header
for f in "${PLANS}"/*.md; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  [[ "$base" == "README.md" || "$base" == "BACKLOG.md" ]] && continue
  if ! grep -q '^## Status:' "$f"; then
    err "missing '## Status:' in ${base}"
  fi
  if grep -q 'Completed' "$f" && [[ ! "$f" =~ completed/ ]]; then
    warn "${base} looks Completed but is still under plans/ (move to plans/completed/)"
  fi
done

# Completed plans must have Completed status
if [[ -d "${PLANS}/completed" ]]; then
  for f in "${PLANS}/completed"/*.md; do
    [[ -f "$f" ]] || continue
    if ! grep -qE '(^## Status:.*Completed|^\*\*Status:\*\* Completed)' "$f"; then
      err "plans/completed/$(basename "$f") missing Completed status"
    fi
  done
fi

# Numbering: NN_ prefix on plan files (warn on gaps)
nums=()
for f in "${PLANS}"/*.md; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  [[ "$base" =~ ^([0-9]{2})_ ]] || continue
  nums+=("${BASH_REMATCH[1]}")
done
if [[ -d "${PLANS}/completed" ]]; then
  for f in "${PLANS}/completed"/*.md; do
    [[ -f "$f" ]] || continue
    base="$(basename "$f")"
    [[ "$base" =~ ^([0-9]{2})_ ]] || continue
    nums+=("${BASH_REMATCH[1]}")
  done
fi
if [[ ${#nums[@]} -gt 0 ]]; then
  max="$(printf '%s\n' "${nums[@]}" | sort -n | tail -1)"
  for ((i=1; i<10#${max}; i++)); do
  n=$(printf '%02d' "$i")
    found=0
    for x in "${nums[@]}"; do [[ "$x" == "$n" ]] && found=1; done
    [[ $found -eq 0 ]] && warn "gap in plan numbering: missing plan ${n}_"
  done
fi

if [[ $failed -ne 0 ]]; then
  exit 1
fi
echo "lint-plans: OK"
