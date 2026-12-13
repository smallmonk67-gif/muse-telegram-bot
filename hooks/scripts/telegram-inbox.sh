#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

# Telegram inbox hook: wake an agent when the daemon has queued messages,
# or when the daemon heartbeat is stale (so the agent can restart it).
# This script has no connector credentials and makes no network calls;
# it only checks local files written by telegram_daemon.py.

STATE_DIR="/home/hatch/workspace/custom-connectors/custom.telegram/state"
INBOX="$STATE_DIR/inbox.jsonl"
HEARTBEAT="$STATE_DIR/daemon_heartbeat"
NOW="$(date +%s)"

# 1. New messages queued by the daemon?
if [[ -s "$INBOX" ]]; then
  COUNT="$(wc -l < "$INBOX" | tr -d ' ')"
  if [[ "${HATCH_HOOK_DRY_RUN:-0}" == "1" ]]; then
    wake "telegram inbox has $COUNT message(s) (dry run, inbox not moved)" \
      "{\"kind\":\"inbox\",\"count\":$COUNT,\"dry_run\":true}"
  fi
  # Atomically claim the inbox so the next poll does not wake again for
  # the same messages. New arrivals create a fresh inbox.jsonl.
  CLAIMED="$STATE_DIR/inbox_wake_${NOW}_$$.jsonl"
  if mv "$INBOX" "$CLAIMED" 2>/dev/null; then
    wake "telegram inbox has $COUNT message(s)" \
      "{\"kind\":\"inbox\",\"count\":$COUNT,\"inbox_file\":\"$CLAIMED\"}"
  else
    silent "telegram inbox was claimed by another poll"
  fi
fi

# 2. Daemon dead? Heartbeat is written every poll loop (~25s max).
# Throttle daemon-dead wakes to once per 5 minutes via hook state.
HB=0
if [[ -f "$HEARTBEAT" ]]; then
  HB="$(cat "$HEARTBEAT" 2>/dev/null || echo 0)"
fi
case "$HB" in ''|*[!0-9]*) HB=0 ;; esac
AGE=$(( NOW - HB ))
# Intentional idle shutdown (watchdog 2h idle exit): do not revive.
# Marker is cleared by the daemon on its next start.
if [[ -f "$STATE_DIR/idle_shutdown" ]]; then
  MARKER="$(cat "$STATE_DIR/idle_shutdown" 2>/dev/null || echo 0)"
  case "$MARKER" in ''|*[!0-9]*) MARKER=0 ;; esac
  if [[ "$MARKER" -ge "$HB" ]]; then
    silent "telegram daemon intentionally idle-shut-down, not reviving"
  fi
fi
if [[ "$AGE" -gt 35 ]]; then
  # Idle check independent of the marker: if a runtime restart killed the
  # watchdog before it could idle-exit and write the marker, the marker is
  # stale and this hook would otherwise revive the daemon on every later
  # runtime wake, defeating watchdog_idle_hours. Check last Telegram
  # activity (history/inbox mtime) against the setting directly.
  # Fails open ("revive") on any error, and respects infinite idle /
  # watchdog_revival_activity=true settings.
  IDLE_STATE="$(python3 -c '
import json, os, sys
state, now = sys.argv[1], int(sys.argv[2])
try:
    cfg = json.load(open(os.path.join(state, "settings.json")))
except Exception:
    cfg = {}
idle = cfg.get("watchdog_idle_hours", 2)
if idle in (0, "infinite", None) or cfg.get("watchdog_revival_activity", False):
    print("revive"); raise SystemExit
mtimes = [os.path.getmtime(os.path.join(state, f))
          for f in ("history.jsonl", "inbox.jsonl")
          if os.path.exists(os.path.join(state, f))]
last = max(mtimes) if mtimes else now
print("idle" if now - last > float(idle) * 3600 else "revive")
' "$STATE_DIR" "$NOW" 2>/dev/null || echo revive)"
  if [[ "$IDLE_STATE" == "idle" ]]; then
    silent "telegram daemon dead but past idle window, not reviving (morning cron / main chat revives)"
  fi
  LAST_WAKE="$(hook_state_get | jq -r '.last_daemon_dead_wake // 0')"
  case "$LAST_WAKE" in ''|*[!0-9]*) LAST_WAKE=0 ;; esac
  if [[ $(( NOW - LAST_WAKE )) -lt 60 ]]; then
    silent "telegram daemon heartbeat stale (${AGE}s) but already woke recently"
  fi
  hook_state_set "{\"last_daemon_dead_wake\":$NOW}"
  wake "telegram daemon heartbeat stale (${AGE}s), restart it" \
    "{\"kind\":\"daemon_dead\",\"heartbeat_age_secs\":$AGE}"
fi

silent "telegram inbox empty, daemon heartbeat fresh (${AGE}s)"
