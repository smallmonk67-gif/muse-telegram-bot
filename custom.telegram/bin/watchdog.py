#!/usr/bin/env python3
"""Keepalive watchdog: checks daemon heartbeat every 30s, restarts daemon
if stale. Plain Python, no AI, no tokens. Logs to state/watchdog.log."""
import fcntl, os, subprocess, sys, time

BASE = os.path.expanduser("~/workspace/custom-connectors/custom.telegram")
STATE = os.path.join(BASE, "state")
HB = os.path.join(STATE, "daemon_heartbeat")
LOG = os.path.join(STATE, "watchdog.log")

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
while True:
    try:
        age = int(time.time()) - int(open(HB).read().strip())
    except Exception:
        age = 9999
    if age > 35:
        log(f"heartbeat stale ({age}s), restarting daemon")
        subprocess.Popen(
            [sys.executable, os.path.join(BASE, "bin/telegram_daemon.py")],
            stdout=open(os.path.join(STATE, "daemon.log"), "a"),
            stderr=subprocess.STDOUT, start_new_session=True)
        time.sleep(10)
    time.sleep(30)
