#!/usr/bin/env bash
# UNTESTED SKETCH. The Windows implementation in reap_hung_headless.ps1 is
# the one that has actually run in production. This file is the same idea
# expressed with pgrep, written from the man pages and never exercised.
# Read it, run it with DRY_RUN=1 until you believe it, then delete this
# banner and take ownership of it.
#
# Same two-condition targeting as the PowerShell version:
#   1. the executable path is under the headless runtime directory
#   2. the command line carries the headless marker
# plus the age gate. All three must hold.

set -uo pipefail

MAX_AGE_MINUTES="${MAX_AGE_MINUTES:-90}"
HEADLESS_ROOT="${HEADLESS_ROOT:-$HOME/.local/share/claude/claude-code}"
MARKER="${MARKER:---output-format stream-json}"
LOG_PATH="${LOG_PATH:-$(dirname "$0")/../data/reaper.log}"
DRY_RUN="${DRY_RUN:-0}"

mkdir -p "$(dirname "$LOG_PATH")" 2>/dev/null || true

log() {
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" | tee -a "$LOG_PATH"
}

max_age_seconds=$(( MAX_AGE_MINUTES * 60 ))
reaped=0

# pgrep -f matches against the full command line. The marker check is the
# cheap filter; the executable path check is the one that keeps an editor
# extension or a desktop app of the same name out of the target set.
while read -r pid; do
  [ -z "$pid" ] && continue
  [ "$pid" = "$$" ] && continue   # never match ourselves

  # Resolve the real executable. /proc on Linux, lsof fallback elsewhere.
  if [ -r "/proc/$pid/exe" ]; then
    exe="$(readlink -f "/proc/$pid/exe" 2>/dev/null || echo '')"
  else
    exe="$(ps -p "$pid" -o comm= 2>/dev/null || echo '')"
  fi
  case "$exe" in
    "$HEADLESS_ROOT"*) ;;
    *) continue ;;
  esac

  # etimes is elapsed seconds. An unreadable age is not an old age.
  age="$(ps -p "$pid" -o etimes= 2>/dev/null | tr -d ' ')"
  [ -z "$age" ] && continue
  [ "$age" -lt "$max_age_seconds" ] && continue

  if [ "$DRY_RUN" = "1" ]; then
    log "DRY RUN would reap pid $pid, age $((age / 60)) min"
  else
    if kill -9 "$pid" 2>/dev/null; then
      log "reaped pid $pid, age $((age / 60)) min"
      reaped=$((reaped + 1))
    else
      log "could not kill pid $pid (gone already, or not ours)"
    fi
  fi
done < <(pgrep -f -- "$MARKER" 2>/dev/null)

if [ "$reaped" -eq 0 ]; then
  log 'sweep clean, nothing to reap'
fi

# Schedule it the same way as the Windows version, every 30 minutes:
#   */30 * * * * /bin/bash <your-repo>/reaper/reap_hung_headless.sh
