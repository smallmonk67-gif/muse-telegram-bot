#!/usr/bin/env python3
"""Telegram daemon for the Muse bot @YOUR_BOT_USERNAME.

Boring, deterministic half of the OpenClaw-style split (built 2026-12-11):
long-poll Telegram, preprocess media (download photos/videos/documents,
extract video frames, transcribe voice/audio with Vosk small), append each
message as one JSON line to state/inbox.jsonl, advance the update offset.
It never replies and contains no AI. A hook polls the inbox file and wakes
an agent, which reads the entries and replies on Telegram.

Credential access: calls telegram.py, which uses the Secure Vault surrogate.
That only swaps in when this process runs through the agent tool environment
(background exec), which is how it is started. It does not contain the token.
"""
import fcntl
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

BASE = "/home/hatch/workspace/custom-connectors/custom.telegram"
BIN = os.path.join(BASE, "bin")
STATE = os.path.join(BASE, "state")
DOWNLOADS = os.path.join(BASE, "downloads")
TELEGRAM = os.path.join(BIN, "telegram.py")
VOSK_SCRIPT = os.path.join(BIN, "transcribe_vosk.py")
VENV_PYTHON = "/home/hatch/workspace/whisper-venv/bin/python"
INBOX = os.path.join(STATE, "inbox.jsonl")
HISTORY = os.path.join(STATE, "history.jsonl")
OFFSET_FILE = os.path.join(STATE, "last_update_id")
HEARTBEAT = os.path.join(STATE, "daemon_heartbeat")
LOG_FILE = os.path.join(STATE, "daemon.log")
ALLOWLIST = {111111111: "Owner Name"}  # TODO: your Telegram user ID(s)
MAX_DOWNLOAD = 20_000_000


def log(msg):
    line = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def heartbeat():
    try:
        with open(HEARTBEAT, "w") as f:
            f.write(str(int(time.time())))
    except OSError:
        pass


def heartbeat_thread():
    # the owner asked for faster revival 2026-12-11: heartbeat every 10s from a
    # thread, so long preprocessing no longer looks like death and the
    # hook can use a 35s dead threshold.
    while True:
        heartbeat()
        time.sleep(10)


def run(cmd, timeout=60):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def telegram_cmd(*args, timeout=60):
    r = run(["python3", TELEGRAM, *args], timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"telegram.py {args[0]} failed rc={r.returncode}: {r.stderr[-500:]} {r.stdout[-500:]}")
    return json.loads(r.stdout)


def download(file_id, out_path):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    result = telegram_cmd("download", "--file-id", file_id, "--out", out_path, timeout=90)
    return result.get("size_bytes")


def load_settings():
    try:
        with open(os.path.join(STATE, "settings.json")) as f:
            return json.load(f)
    except Exception:
        return {}


def transcribe(path):
    # Engine is switchable by the owner via Telegram /transcription command;
    # settings.json is re-read per message so changes apply immediately.
    engine = load_settings().get("transcription_engine", "vosk")
    if engine == "whisper":
        out_dir = os.path.join(DOWNLOADS, "whisper_out")
        os.makedirs(out_dir, exist_ok=True)
        r = run([VENV_PYTHON, "/opt/muse/assets/audio/transcribe_chunks.py",
                 "--model", "/home/hatch/workspace/models/whisper-tiny",
                 "--output-dir", out_dir, "--language", "en", path], timeout=300)
        txt = ""
        for name in sorted(os.listdir(out_dir)):
            if name.endswith(".txt"):
                txt = open(os.path.join(out_dir, name)).read().strip()
        if txt:
            return txt
    r = run([VENV_PYTHON, VOSK_SCRIPT, path], timeout=180)
    out = r.stdout.strip()
    if "=>" in out:
        return out.split("=>", 1)[1].strip()
    return ""


def video_frames(path, update_id):
    frames_dir = os.path.join(DOWNLOADS, f"{update_id}_frames")
    os.makedirs(frames_dir, exist_ok=True)
    duration = None
    try:
        r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "json", path], timeout=30)
        duration = float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        pass
    fps = 1.0
    if duration and duration > 8:
        fps = 8.0 / duration
    run(["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", f"fps={fps}",
         os.path.join(frames_dir, "frame_%03d.jpg")], timeout=120)
    frames = sorted(os.path.join(frames_dir, n) for n in os.listdir(frames_dir)
                    if n.endswith(".jpg"))[:8]
    return duration, frames


def preprocess(entry, msg):
    """Fill entry with local media paths / transcript. Errors are recorded,
    not raised, so one bad file cannot poison the poll loop."""
    uid = entry["update_id"]
    try:
        if msg.get("photo"):
            largest = msg["photo"][-1]
            out = os.path.join(DOWNLOADS, f"{uid}.jpg")
            entry["media"] = {"kind": "photo", "path": out,
                              "width": largest.get("width"), "height": largest.get("height"),
                              "size_bytes": download(largest["file_id"], out)}
        elif msg.get("voice") or msg.get("audio"):
            obj = msg.get("voice") or msg["audio"]
            kind = "voice" if msg.get("voice") else "audio"
            ext = ".ogg" if kind == "voice" else ".mp3"
            out = os.path.join(DOWNLOADS, f"{uid}{ext}")
            size = download(obj["file_id"], out)
            entry["media"] = {"kind": kind, "path": out, "duration": obj.get("duration"),
                              "size_bytes": size, "transcript": transcribe(out),
                              "transcript_engine": "vosk-small-en-us-0.15"}
        elif msg.get("video") or msg.get("video_note"):
            obj = msg.get("video") or msg["video_note"]
            entry["media"] = handle_video(obj, uid, "video")
        elif msg.get("sticker"):
            obj = msg["sticker"]
            out = os.path.join(DOWNLOADS, f"{uid}.webp")
            size = None
            if not obj.get("is_animated") and not obj.get("is_video"):
                size = download(obj["file_id"], out)
            entry["media"] = {"kind": "sticker", "path": out if size else None,
                              "emoji": obj.get("emoji"), "set_name": obj.get("set_name"),
                              "size_bytes": size}
        elif msg.get("document"):
            obj = msg["document"]
            mime = obj.get("mime_type") or ""
            name = obj.get("file_name") or f"{uid}"
            ext = os.path.splitext(name)[1] or ".bin"
            if mime.startswith("video/"):
                entry["media"] = handle_video(obj, uid, "video")
                entry["media"]["file_name"] = name
            elif mime.startswith("audio/"):
                out = os.path.join(DOWNLOADS, f"{uid}{ext}")
                size = download(obj["file_id"], out)
                entry["media"] = {"kind": "audio", "path": out, "file_name": name,
                                  "mime_type": mime, "size_bytes": size,
                                  "transcript": transcribe(out),
                                  "transcript_engine": "vosk-small-en-us-0.15"}
            elif mime.startswith("image/"):
                out = os.path.join(DOWNLOADS, f"{uid}{ext}")
                entry["media"] = {"kind": "photo", "path": out, "file_name": name,
                                  "mime_type": mime,
                                  "size_bytes": download(obj["file_id"], out)}
            else:
                out = os.path.join(DOWNLOADS, f"{uid}{ext}")
                size = obj.get("file_size")
                if size and size > MAX_DOWNLOAD:
                    entry["media"] = {"kind": "document", "path": None, "file_name": name,
                                      "mime_type": mime, "size_bytes": size,
                                      "error": "too large for Bot API download (>20 MB)"}
                else:
                    entry["media"] = {"kind": "document", "path": out, "file_name": name,
                                      "mime_type": mime,
                                      "size_bytes": download(obj["file_id"], out)}
    except Exception as e:  # keep the message, let the agent retry / explain
        entry.setdefault("media", {"kind": "unknown"})
        entry["media"]["error"] = str(e)[-500:]
        log(f"update {uid} preprocess error: {e}")


def handle_video(obj, uid, kind):
    size = obj.get("file_size")
    if size and size > MAX_DOWNLOAD:
        return {"kind": kind, "path": None, "duration": obj.get("duration"),
                "width": obj.get("width"), "height": obj.get("height"),
                "size_bytes": size, "error": "too large for Bot API download (>20 MB)"}
    out = os.path.join(DOWNLOADS, f"{uid}.mp4")
    downloaded = download(obj["file_id"], out)
    duration, frames = video_frames(out, uid)
    transcript = ""
    try:
        wav = os.path.join(DOWNLOADS, f"{uid}_audio.wav")
        run(["ffmpeg", "-y", "-v", "error", "-i", out, "-vn", "-ac", "1",
             "-ar", "16000", wav], timeout=60)
        if os.path.exists(wav) and os.path.getsize(wav) > 1000:
            transcript = transcribe(wav)
    except Exception as e:
        log(f"update {uid} video audio error: {e}")
    return {"kind": kind, "path": out, "duration": duration or obj.get("duration"),
            "width": obj.get("width"), "height": obj.get("height"),
            "size_bytes": downloaded, "frames": frames,
            "transcript": transcript, "transcript_engine": "vosk-small-en-us-0.15"}


# Typing indicator: Telegram shows "typing..." for ~5s per sendChatAction,
# so ping every 4s from the moment the daemon receives an allowlisted
# message, through preprocessing, hook wake-up, and agent thinking, until
# the woken agent records its reply in history.jsonl (direction=out with
# in_reply_to_update_id) or 180s pass. This covers agent thinking time,
# which the agent itself cannot ping during inference.
_typing_lock = threading.Lock()
_typing_pending = {}  # chat_id -> {update_id: expiry_epoch}


def _reply_recorded(update_id):
    try:
        with open(HISTORY) as f:
            lines = f.readlines()[-200:]
    except OSError:
        return False
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("direction") == "out" and obj.get("in_reply_to_update_id") == update_id:
            return True
    return False


def _typing_loop(chat_id):
    while True:
        with _typing_lock:
            pending = _typing_pending.get(chat_id, {})
            now = time.time()
            pending = {uid: exp for uid, exp in pending.items()
                       if exp > now and not _reply_recorded(uid)}
            if pending:
                _typing_pending[chat_id] = pending
            else:
                _typing_pending.pop(chat_id, None)
                return
        try:
            telegram_cmd("sendchataction", "--chat-id", str(chat_id),
                         "--action", "typing", timeout=15)
        except Exception as e:
            log(f"typing indicator failed for chat {chat_id}: {str(e)[-200:]}")
            return
        time.sleep(4)


def start_typing(chat_id, update_id):
    if chat_id is None:
        return
    with _typing_lock:
        pending = _typing_pending.setdefault(chat_id, {})
        already_running = bool(pending)
        pending[update_id] = time.time() + 180
    if not already_running:
        threading.Thread(target=_typing_loop, args=(chat_id,), daemon=True).start()


def append_jsonl(path, obj):
    with open(path, "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def process_callback(uid, cb):
    sender = cb.get("from") or {}
    if sender.get("is_bot"):
        return
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    data = cb.get("data") or ""
    label, question = data, msg.get("text")
    if data.startswith("opt:"):
        try:
            _, opt_id, idx = data.split(":", 2)
            with open(os.path.join(STATE, "pending_options.json")) as f:
                pending = json.load(f)
            record = pending.get(opt_id) or {}
            label = record["options"][int(idx)]
            question = record.get("question") or question
        except Exception:
            pass
    name = " ".join(p for p in [sender.get("first_name"), sender.get("last_name")] if p)
    entry = {
        "update_id": uid,
        "kind": "callback",
        "message_id": msg.get("message_id"),
        "date": msg.get("date"),
        "chat_id": chat.get("id"),
        "chat_type": chat.get("type"),
        "chat_title": chat.get("title"),
        "from_id": sender.get("id"),
        "from_name": name or sender.get("username"),
        "from_username": sender.get("username"),
        "allowlisted": sender.get("id") in ALLOWLIST,
        "text": label,
        "caption": None,
        "callback_query_id": cb.get("id"),
        "callback_data": data,
        "question": question,
        "service": None,
        "media": None,
    }
    if entry["allowlisted"]:
        start_typing(entry["chat_id"], uid)
    # Answer the callback immediately: Telegram's answer window is short and
    # the woken agent may take ~10-20s, which returned HTTP 400 on the first
    # real tap (2026-12-11). Deterministic, so the daemon does it.
    try:
        telegram_cmd("answercallbackquery", "--callback-query-id", str(cb.get("id")),
                     timeout=15)
    except Exception as e:
        log(f"update {uid}: answercallbackquery failed: {str(e)[-200:]}")
    append_jsonl(INBOX, entry)
    append_jsonl(HISTORY, {"direction": "in", **entry})
    log(f"update {uid} | chat {entry['chat_id']} ({entry['chat_title'] or entry['chat_type']}) "
        f"| {entry['from_name']} ({entry['from_id']}) | callback: {label[:120]!r} -> inbox")


def process_reaction(uid, mr):
    sender = mr.get("user") or {}
    if sender.get("is_bot"):
        return
    chat = mr.get("chat") or {}
    def emojis(reactions):
        return [r.get("emoji") or r.get("custom_emoji_id") or r.get("type")
                for r in (reactions or [])]
    old, new = emojis(mr.get("old_reaction")), emojis(mr.get("new_reaction"))
    name = " ".join(p for p in [sender.get("first_name"), sender.get("last_name")] if p)
    entry = {
        "update_id": uid, "kind": "reaction",
        "message_id": mr.get("message_id"), "date": mr.get("date"),
        "chat_id": chat.get("id"), "chat_type": chat.get("type"),
        "chat_title": chat.get("title"),
        "from_id": sender.get("id"), "from_name": name or sender.get("username"),
        "from_username": sender.get("username"),
        "allowlisted": sender.get("id") in ALLOWLIST,
        "text": None, "caption": None, "service": None, "media": None,
        "old_reaction": old, "new_reaction": new,
        "added": [e for e in new if e not in old],
        "removed": [e for e in old if e not in new],
    }
    append_jsonl(INBOX, entry)
    append_jsonl(HISTORY, {"direction": "in", **entry})
    log(f"update {uid} | chat {entry['chat_id']} ({entry['chat_title'] or entry['chat_type']}) "
        f"| {entry['from_name']} ({entry['from_id']}) | reaction on msg {entry['message_id']}: "
        f"+{entry['added']} -{entry['removed']} -> inbox")


def process_poll_answer(uid, pa):
    sender = pa.get("user") or {}
    if sender.get("is_bot"):
        return
    name = " ".join(p for p in [sender.get("first_name"), sender.get("last_name")] if p)
    entry = {
        "update_id": uid, "kind": "poll_answer",
        "poll_id": pa.get("poll_id"),
        "option_ids": pa.get("option_ids"),
        "chat_id": None, "chat_type": None, "chat_title": None,
        "from_id": sender.get("id"), "from_name": name or sender.get("username"),
        "from_username": sender.get("username"),
        "allowlisted": sender.get("id") in ALLOWLIST,
        "text": None, "caption": None, "service": None, "media": None,
    }
    append_jsonl(INBOX, entry)
    append_jsonl(HISTORY, {"direction": "in", **entry})
    log(f"update {uid} | poll answer | {entry['from_name']} ({entry['from_id']}) "
        f"| poll {entry['poll_id']} options {entry['option_ids']} -> inbox")


def process_poll(uid, poll):
    entry = {
        "update_id": uid, "kind": "poll_results",
        "poll_id": poll.get("id"), "question": poll.get("question"),
        "options": poll.get("options"), "total_voter_count": poll.get("total_voter_count"),
        "is_closed": poll.get("is_closed"), "is_anonymous": poll.get("is_anonymous"),
        "chat_id": None, "chat_type": None, "chat_title": None,
        "from_id": None, "from_name": None, "from_username": None,
        "allowlisted": True,
        "text": None, "caption": None, "service": None, "media": None,
    }
    append_jsonl(INBOX, entry)
    append_jsonl(HISTORY, {"direction": "in", **entry})
    log(f"update {uid} | poll results | {entry['question']!r} "
        f"votes {entry['total_voter_count']} closed {entry['is_closed']} -> inbox")


def process_update(update):
    uid = update["update_id"]
    if update.get("message_reaction"):
        process_reaction(uid, update["message_reaction"])
        return
    if update.get("message_reaction_count"):
        log(f"update {uid}: anonymous reaction count change, skipping inbox")
        return
    if update.get("poll_answer"):
        process_poll_answer(uid, update["poll_answer"])
        return
    if update.get("poll"):
        process_poll(uid, update["poll"])
        return
    if update.get("callback_query"):
        process_callback(uid, update["callback_query"])
        return
    msg = update.get("message")
    if not msg:
        log(f"update {uid}: no message (edited/etc), skipping inbox")
        return
    sender = msg.get("from") or {}
    if sender.get("is_bot"):
        log(f"update {uid}: bot message, skipping")
        return
    chat = msg.get("chat") or {}
    name = " ".join(p for p in [sender.get("first_name"), sender.get("last_name")] if p)
    entry = {
        "update_id": uid,
        "message_id": msg.get("message_id"),
        "date": msg.get("date"),
        "chat_id": chat.get("id"),
        "chat_type": chat.get("type"),
        "chat_title": chat.get("title"),
        "from_id": sender.get("id"),
        "from_name": name or sender.get("username"),
        "from_username": sender.get("username"),
        "allowlisted": sender.get("id") in ALLOWLIST,
        "text": msg.get("text"),
        "caption": msg.get("caption"),
        "reply_to_message_id": (msg.get("reply_to_message") or {}).get("message_id"),
        "service": {k: msg[k] for k in ("new_chat_members", "left_chat_member",
                                         "new_chat_title", "group_chat_created")
                    if k in msg} or None,
    }
    if msg.get("location"):
        entry["location"] = msg["location"]
    if msg.get("venue"):
        entry["venue"] = msg["venue"]
    if msg.get("poll"):
        entry["poll"] = msg["poll"]
    if entry["allowlisted"] and not (entry["service"] and not entry["text"]
                                     and not entry["caption"]):
        start_typing(entry["chat_id"], uid)
    preprocess(entry, msg)
    append_jsonl(INBOX, entry)
    append_jsonl(HISTORY, {"direction": "in", **entry})
    kind = (entry.get("media") or {}).get("kind", "text")
    log(f"update {uid} | chat {entry['chat_id']} ({entry['chat_title'] or entry['chat_type']}) "
        f"| {entry['from_name']} ({entry['from_id']}) | {kind}: "
        f"{(entry.get('text') or entry.get('caption') or '')[:120]!r} -> inbox")


def main():
    os.makedirs(STATE, exist_ok=True)
    os.makedirs(DOWNLOADS, exist_ok=True)
    lock = open(os.path.join(STATE, "daemon.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another daemon instance holds the lock, exiting")
        return 1
    if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 5_000_000:
        os.replace(LOG_FILE, LOG_FILE + ".old")
    log(f"telegram daemon starting, pid {os.getpid()}")
    threading.Thread(target=heartbeat_thread, daemon=True).start()
    failures = 0
    while True:
        heartbeat()
        try:
            with open(OFFSET_FILE) as f:
                offset = int(f.read().strip()) + 1
        except Exception:
            offset = 0
        try:
            data = telegram_cmd("getupdates", "--offset", str(offset),
                                "--timeout", "25",
                                "--allowed-updates",
                                "message,edited_message,callback_query,message_reaction,message_reaction_count,poll,poll_answer",
                                timeout=40)
            failures = 0
        except Exception as e:
            failures += 1
            log(f"getupdates failed ({failures}): {str(e)[-300:]}")
            heartbeat()
            time.sleep(min(5 * failures, 60))
            continue
        for update in data.get("result", []):
            try:
                process_update(update)
            except Exception as e:
                log(f"update {update.get('update_id')} failed: {e}")
            # Advance offset even on failure: inbox/history already hold what
            # we could save, and reprocessing would duplicate replies.
            with open(OFFSET_FILE, "w") as f:
                f.write(str(update["update_id"]))
            heartbeat()


if __name__ == "__main__":
    sys.exit(main())
