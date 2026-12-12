#!/usr/bin/env python3
"""Keepalive watchdog: checks daemon heartbeat every 30s, restarts daemon
if stale. Plain Python, no AI, no tokens. Logs to state/watchdog.log."""
import fcntl, json, os, subprocess, sys, time

BASE = os.path.expanduser("~/workspace/custom-connectors/custom.telegram")
STATE = os.path.join(BASE, "state")
HB = os.path.join(STATE, "daemon_heartbeat")
LOG = os.path.join(STATE, "watchdog.log")
# Defaults let the runtime die when idle. settings.json can override:
#   "watchdog_idle_hours": 2 (default) | 0 or "infinite" = never idle-exit
#   "watchdog_revival_activity": false (default) | true = restarting the
#       watchdog counts as activity, resetting the idle clock
def load_settings():
    try:
        with open(os.path.join(STATE, "settings.json")) as f:
            return json.load(f)
    except Exception:
        return {}

def log(msg):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}] {msg}"
    with open(LOG, "a") as f:
        f.write(line + "\n")
    print(line, flush=True)

lock = open(os.path.join(STATE, "watchdog.lock"), "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    log("another watchdog holds the lock, exiting")
    sys.exit(0)

log(f"watchdog starting, pid {os.getpid()}")
started = time.time()
while True:
    try:
        age = int(time.time()) - int(open(HB).read().strip())
    except Exception:
        age = 9999
    try:
        last_activity = max(os.path.getmtime(os.path.join(STATE, f))
                            for f in ("history.jsonl", "inbox.jsonl")
                            if os.path.exists(os.path.join(STATE, f)))
    except Exception:
        last_activity = time.time()
    cfg = load_settings()
    idle_hours = cfg.get("watchdog_idle_hours", 2)
    if cfg.get("watchdog_revival_activity", False):
        last_activity = max(last_activity, started)
    if idle_hours not in (0, "infinite", None) and \
            time.time() - last_activity > float(idle_hours) * 3600:
        log(f"idle over {idle_hours}h, stopping daemon and watchdog so the VM can sleep")
        with open(os.path.join(STATE, "idle_shutdown"), "w") as f:
            f.write(str(int(time.time())))  # hook: intentional, do not revive
        subprocess.run(["pkill", "-f", "telegram_daemon.py"])
        break
    if age > 35:
        log(f"heartbeat stale ({age}s), restarting daemon")
        subprocess.Popen(
            [sys.executable, os.path.join(BASE, "bin/telegram_daemon.py")],
            stdout=open(os.path.join(STATE, "daemon.log"), "a"),
            stderr=subprocess.STDOUT, start_new_session=True)
        time.sleep(10)
    time.sleep(30)
