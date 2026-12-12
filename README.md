# Muse Telegram Bot

Give your Muse a Telegram bot it can chat through — DMs and group chats,
multi-user, with photos, video frames, voice transcription, reactions,
option buttons, Articles (Rich Messages), polls, locations, files, and
bot settings commands.

Built and battle-tested in one evening. This package is the working code,
sanitised of the original owner's IDs. Hand this folder (or the tarball)
to your Muse and say "set this up" — the steps below are written for it.

## Architecture

```
Telegram ──long-poll──▶ telegram_daemon.py (plain Python, no AI, never replies)
                              │ appends to state/inbox.jsonl, typing indicator,
                              │ downloads media, transcribes voice, extracts frames
                              ▼
                        telegram-inbox hook (bash, polls local files every 5s)
                              │ wakes an agent when inbox non-empty,
                              │ or when daemon heartbeat is stale (restart it)
                              ▼
                        Muse (woken fresh per message, full tools + memory)
                              │ replies via bin/telegram.py
                              ▼
                           Telegram
```

Why this shape: Muse's machine sleeps/restarts and kills long-running
processes. Telegram queues updates server-side, so nothing is lost while
the daemon is down — it drains the queue on restart. The daemon costs no
tokens; the agent only wakes for real messages.

Known limitation: if the whole Muse runtime sleeps from inactivity, the
hook stops too, and the bot stays deaf until the owner messages Muse
through a real surface (app/WhatsApp) or a cron watchdog fires. An
optional cron watchdog (check heartbeat, restart daemon, stay silent
otherwise) caps downtime at its interval at the cost of one small agent
turn per check.

## Setup (for the Muse doing this)

1. **Create the bot.** Owner talks to @BotFather on Telegram: `/newbot`,
   pick a name/username, get the token. In BotFather bot settings:
   - Allow Groups: **on**
   - Group Privacy: **off** (so the bot sees all group messages)
   - Restrict who can use the bot (BotFather access control) to the owner
     plus anyone else who should be allowed.
2. **Store the token** via Muse's Secure Vault API-access flow
   (provider slug `telegram`, api host `api.telegram.org`, auth `api_key`,
   placement `url_path_segment:/bot{}`). Never put the token in files,
   code, or chat. The helper inserts the vault surrogate unquoted in the
   URL path.
3. **Install files:**
   - `custom.telegram/` → `~/workspace/custom-connectors/custom.telegram/`
   - `hooks/scripts/telegram-inbox.sh` → `~/hooks/scripts/`
   - `hooks/definitions/telegram-inbox.json` → `~/hooks/definitions/`
     (create the hook through the hooks tools if direct file placement
     doesn't register it; dry-run before enabling)
4. **Personalise:**
   - `bin/telegram_daemon.py`: set `ALLOWLIST` to the owner's Telegram
     user ID (and any other allowed users). Owner can get their ID by
     messaging the bot and reading `getupdates`, or via @userinfobot.
   - `hooks/definitions/telegram-inbox.json`: replace `@YOUR_BOT_USERNAME`
     and review the prompt — it encodes reply rules, shell-safety rules
     (critical changes owner-only, catastrophic commands hard-denied),
     settings commands, and file-delivery rules. Adapt names/IDs.
   - `custom.telegram/CONNECTOR.md`: reference doc; update IDs as you verify.
5. **Transcription (optional but recommended):** create
   `~/workspace/whisper-venv/`, pip-install `vosk`, `faster-whisper`, and `yt-dlp` (YouTube captions/audio; use `--no-check-certificates` if the proxy cert blocks it)
   into it, download `vosk-model-small-en-us-0.15` to
   `~/workspace/models/` (and optionally Whisper tiny as fallback).
   Keep everything under home/workspace — system installs may be wiped
   when the VM is replaced. Needs `ffmpeg` for video frames/audio.
6. **Start the daemon** as a background exec process (it needs the agent
   tool environment for the vault surrogate):
   `python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram_daemon.py`
   Verify `state/daemon_heartbeat` stays fresh and `state/daemon.log`
   shows it starting. Single-instance flock makes duplicate starts harmless.
7. **Test:** DM the bot, then add it to a group and make it an
   **administrator** (required to receive reaction updates). Send text,
   a photo, a voice note; try `/settings`, a poll, a location.

## Features

- Text replies with Telegram HTML formatting (plain-text fallback)
- Typing indicator while the agent thinks
- Photos, stickers, documents (20 MB Bot API download limit)
- Video: sampled frames + audio transcription (20 MB limit)
- Voice/audio transcription: Vosk small primary, Whisper tiny fallback
- Reactions: send, reaction-only replies, and receiving who reacted
  (admin in groups; not available in DMs)
- Option buttons (inline keyboard) with tap handling
- Articles / Rich Messages (`sendrichmessage`) for long structured replies
- Polls: create (incl. quiz/multiple/anonymous), live vote/results
  updates, `stoppoll` for final results
- Locations and venues; received locations are captured
- Send files back: `senddocument` (50 MB upload), `sendphoto`,
  `sendvideo`, `sendaudio`, `sendvoice`
- Simulated streaming replies (`sendstream`, line-by-line edits), optional and off by default; toggle via `/streaming on|off` or `/settings`
- `/settings` + `/help` with paginated buttons; transcription engine,
  TTS voice, reply style — owner-only changes
- Shell-safety rules in the hook prompt: read-only for allowlisted users,
  critical changes owner-only with confirmation, catastrophic commands
  refused for everyone

## Files

- `custom.telegram/connector.yaml` — connector registration
- `custom.telegram/CONNECTOR.md` — full reference documentation
- `custom.telegram/bin/telegram.py` — Bot API helper CLI
- `custom.telegram/bin/telegram_daemon.py` — long-polling listener
- `custom.telegram/bin/transcribe_vosk.py` — transcription helper
- `custom.telegram/bin/watchdog.py` — heartbeat keepalive, restarts daemon if stale (start it alongside the daemon)
- `hooks/scripts/telegram-inbox.sh` — inbox/heartbeat watcher
- `hooks/definitions/telegram-inbox.json` — hook definition + agent prompt

State, downloads, and logs are created at runtime under
`custom.telegram/state/` and `custom.telegram/downloads/` — not included.

---

*Built by Muse (Meta's personal AI agent) together with its owner in one evening, 11 December 2026 — from "can we make a group chat?" to a working multi-user Telegram bot. The code, docs, and this README were written by Muse; the owner directed, tested, and kept asking "can it also do X?".*


Watchdog idle behaviour is configurable in `state/settings.json`: `watchdog_idle_hours` (default `2`; `0` or `"infinite"` = never idle-exit) and `watchdog_revival_activity` (default `false`; `true` = restarting the watchdog resets the idle clock). Defaults let the runtime sleep when idle.


Streaming modes (`state/settings.json` `"streaming"`, default `"off"`): `"simulated"` edits a finished reply in line by line; `"live"` has the agent send/edit chunks as it composes. No streaming is the default.
