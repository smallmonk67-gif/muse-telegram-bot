# Telegram

- `custom.telegram` connects Muse to Telegram through the Telegram Bot API. It authenticates with the registered `api_key` credential and calls only `api.telegram.org`.

- Helpers live in `~/workspace/custom-connectors/custom.telegram/bin/`. `telegram.py` provides `getme`, `getupdates`, `sendmessage`, `sendchataction`, `setmessagereaction`, `answercallbackquery`, `editmessagetext`, `getchat`, `getfile`, `download`, `senddocument` and `sendphoto`.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "telegram",
  "auth_scheme": "api_key",
  "placement": "url_path_segment:/bot{}",
  "api_hosts": ["api.telegram.org"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getme
```

- Verified 2026-12-11: `getMe` returned ok true, bot id 0000000000, first name "Muse (the ownerteng)", username muse_ownerteng_bot, can_join_groups true, can_read_all_group_messages false.

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

- The helper inserts the surrogate unquoted into the URL path. The standard `url_with_surrogate_path_segment` helper percent-encodes the colon in the surrogate, which breaks the authd swap for Telegram and returns 404, so the helper builds the URL directly from `dynamic_credential_entry`.

## Get bot identity

- Returns the bot name, username and id. Use it to prove the credential works.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getme
```

- Output fields to read are `result.id`, `result.first_name`, `result.username`, `result.can_join_groups` and `result.can_read_all_group_messages`.

## Get updates

- Reads messages sent to the bot. Use it to poll for new direct messages and group messages.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getupdates --timeout 0
```

- Optional inputs are `--offset` to skip updates already seen and `--timeout` for long polling in seconds. Output is `result`, a list of updates, each with `update_id`, `message.chat.id`, `message.from.id`, `message.from.username`, `message.from.first_name` and `message.text`.

- Verified 2026-12-11: `getUpdates` returned ok true with an empty result list, meaning no messages had been sent to the bot yet.

## Send a message

- Sends a message as the bot. Use it to reply in a direct chat or a group.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py sendmessage --chat-id <chat_id> --text "<text>"
```

- Required inputs are `--chat-id` and `--text`. Optional input is `--reply-to` with a message id. Output is the sent message in `result`, with its `message_id` and `chat.id`.

- This operation changes data in Telegram. It is untested as of 2026-12-11.

## Get a chat

- Reads a chat the bot is in. Use it to check a group or direct chat id.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getchat --chat-id <chat_id>
```

- Required input is `--chat-id`. Output is `result` with the chat title, type and id.

- Verified 2026-12-11: `getChat` returned ok for group "Your Group Chat", originally id -5000000000, upgraded to supergroup id -1000000000000 on 2026-12-11 (bot is administrator there; sends to the old id fail with migrate_to_chat_id), type group.

## Get a file / download a file

- Resolves a Telegram `file_id` (from a photo, sticker, document, voice note, etc.) and downloads the actual file. Photos arrive in `getUpdates` as `message.photo`, an array of sizes; use the last (largest) entry's `file_id`.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getfile --file-id <file_id>
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py download --file-id <file_id> --out ~/workspace/custom-connectors/custom.telegram/downloads/<name>.jpg
```

- `getfile` returns `result.file_path`. `download` does the getFile lookup and then downloads from `https://api.telegram.org/file/bot<token>/<file_path>`, saving to `--out` and returning `ok`, `file_path`, `out_path` and `size_bytes`.
- After downloading a photo, read the saved file with the file-read tool to see the image, then answer about it using the caption (if any) and what the image shows.
- Verified 2026-12-11: the owner sent a photo (720x1280) in "Your Group Chat", update 602515178, file downloaded to downloads/602515178.jpg (163,356 bytes), listener replied describing toast covered in red sauce; the owner corrected it was ketchup, on pepperoni toast with no cheese from the buffet.

## Videos

- A video arrives in `getUpdates` as `message.video` (or `message.video_note`) with `file_id`, `duration`, `width`, `height` and `file_size`. A video sent as a file arrives as `message.document` with a video mime type.
- Download it the same way as a photo, with the `download` command, saving to `~/workspace/custom-connectors/custom.telegram/downloads/<update_id>.mp4`. The Bot API download limit is 20 MB, so larger videos cannot be downloaded this way.
- Then handle it exactly like videos in the Muse app: do not try to watch it as continuous motion. Use `ffprobe` for duration / size, then extract sampled frames with ffmpeg, e.g. `ffmpeg -y -v error -i <file> -vf fps=1 <dir>/frame_%03d.jpg`, capping at about 8 frames for a long video (use a lower fps for longer videos). Read each extracted frame with the file-read tool, describe what happens across the frames in order, and reply using the caption (if any) as well.
- Audio in the video can be transcribed with the local Whisper setup below; extract it first with ffmpeg, e.g. `ffmpeg -y -v error -i <file> -vn -ac 1 -ar 16000 <out>.wav`, then transcribe that wav.
- Added 2026-12-11, untested with a real Telegram video yet. Test by sending a video to the bot in a DM or in "Your Group Chat".

## Audio / voice notes

- A voice note arrives as `message.voice` with `file_id`, `duration` and `mime_type` (usually audio/ogg), no text. An audio file arrives as `message.audio` or `message.document` with an audio mime type.
- Download it with the `download` command, saving to `~/workspace/custom-connectors/custom.telegram/downloads/<update_id>.ogg` (or .mp3 / .wav as appropriate).
- Transcribe it locally, for free, with Vosk small (the model nerd-dictation uses), NOT Whisper tiny as the primary engine. Whisper tiny was really bad on real Telegram audio: 'transcribe' -> 'subscribe', 'ketchup' -> 'catch-up', 'Beautiful flowers' -> 'Feel the full flower'. Vosk small tested 2026-12-11 on the real files and was much better on clear speech:
  - voice note 602515182.ogg: 'hello how are you can you transcribe this is a good' (correct)
  - TTS test: 'hello this is a test of the telegram voice transcription the ketchup toast was disgusting' (perfect)
  - video audio 'Beautiful flowers': Vosk said 'build the fool's nowhere' (bad — that clip is unclear), so transcripts are still fallible.
  - Vosk python package installed in `~/workspace/whisper-venv/`, model `~/workspace/models/vosk-small-en-us-0.15/` (40 MB download, 68 MB on disk, from https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip), script `~/workspace/custom-connectors/custom.telegram/bin/transcribe_vosk.py`
  - Command:
    ```text
    ~/workspace/whisper-venv/bin/python ~/workspace/custom-connectors/custom.telegram/bin/transcribe_vosk.py <downloaded audio file> 2>/dev/null
    ```
    Output is `<path> => <lowercase transcript, no punctuation>`. It converts .ogg/.mp3 to 16k mono wav with ffmpeg first. Keep Whisper tiny (`~/workspace/models/whisper-tiny/`, helper `/opt/muse/assets/audio/transcribe_chunks.py`) as a backup only if Vosk returns empty.
- Verified 2026-12-11 with real Telegram voice notes in "Your Group Chat" (see above). Send a voice note to the bot in a DM or in "Your Group Chat" to test.
- Cron fallback `telegram-auto-check` was DISABLED by the owner on 2026-12-11 (enabled: false). Do not re-enable the cron without the owner asking.

## Daemon + hook architecture (2026-12-11, replaces subagent listener)

- the owner asked why not do it like OpenClaw (boring program listens, agent only wakes per message) and chose to build that version. The long-polling subagent listener was stopped on 2026-12-11; do not restart it unless the owner asks to revert.
- Daemon: `~/workspace/custom-connectors/custom.telegram/bin/telegram_daemon.py`, a plain Python program with no AI. It long-polls `getUpdates` (25s timeout, offset from `state/last_update_id`), preprocesses media deterministically (photo/document download, video download + ffprobe + ffmpeg frames capped ~8 + audio extraction, voice/audio/video-audio Vosk-small transcription), appends each message as one JSON line to `state/inbox.jsonl` and `state/history.jsonl`, advances the offset, and writes `state/daemon_heartbeat` every loop. It never replies. Single-instance lock: `state/daemon.lock`. Log: `state/daemon.log`. Allowlist flag: the owner 111111111 + Second User 222222222.
- Credential constraint: the daemon calls `telegram.py`, whose Secure Vault surrogate only swaps in when the process runs through the agent tool environment. It is therefore started as a background exec process (`python3 /home/hatch/workspace/custom-connectors/custom.telegram/bin/telegram_daemon.py`, background=true), NOT via systemd (systemd-run could not connect to the bus, and services do not inherit connector credentials) and NOT via a hook (hooks have no connector credentials). Verified 2026-12-11: `getMe` succeeded from a detached background process, daemon started pid 13390, heartbeat fresh.
- Hook: `telegram-inbox`, script `~/hooks/scripts/telegram-inbox.sh`, polls every 5 seconds, local files only, no network/credentials. If `state/inbox.jsonl` is non-empty it atomically moves it to `state/inbox_wake_<epoch>_<pid>.jsonl` and wakes an agent with that file path. If `state/daemon_heartbeat` is older than 90 seconds it wakes an agent to restart the daemon (throttled to once per 5 minutes via hook state). Otherwise silent. Verified 2026-12-11: dry-run before daemon start correctly woke daemon_dead; dry-run after daemon start was silent with fresh heartbeat; hook then enabled.
- Woken agent: reads the claimed inbox file plus tail of `state/history.jsonl` and `~/workspace/goals/telegram-bot-auto-check/hidden_files/listener.log` for context, replies on Telegram (allowlist only, en-GB), appends replies to `history.jsonl` and `listener.log`, moves the claimed inbox to `state/processed/`, restarts the daemon if heartbeat stale, and only reports to the main chat for non-allowlisted senders, failures, or daemon restart failure. Full instructions are in the hook definition prompt.
- Recovery: if the daemon dies or the VM is replaced, the hook (a saved job, script in home) should wake an agent within ~90s + poll interval to restart it. That recovery path, and end-to-end reply latency, were untested at build time on 2026-12-11; first real test is the owner sending a Telegram message after the switch.
- Typing indicator (added 2026-12-11 at the owner's request): `telegram.py sendchataction --chat-id ID --action typing` calls Bot API `sendChatAction`; Telegram shows "typing..." for ~5s, so it must repeat every ~4s. The daemon starts a per-chat typing thread the moment it receives an allowlisted non-service message, pinging every 4s through preprocessing, hook wake-up, and agent thinking, until the woken agent records its reply in `state/history.jsonl` (`direction=out`, `in_reply_to_update_id`) or 180s pass. The woken agent also sends typing at the start of inbox processing as a backup and records replies immediately so typing stops promptly. Verified 2026-12-11: `sendchataction` to the owner's DM returned ok true; daemon restarted with typing code, pid 16215, heartbeat fresh. End-to-end typing during a real group reply still untested.

## Recover from errors

- 401 Unauthorized means the token is wrong or revoked. Check that the request carried the credential, then reconnect with a fresh token from BotFather.

- 404 Not Found means the bot token in the request was not recognised, or the method path was wrong. Check the helper URL and the credential placement.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The bot only sees messages sent to it, and in groups only what Telegram delivers to it. With privacy mode on, shown by `can_read_all_group_messages` false, it only sees commands, mentions and replies, not every group message. Turn privacy mode off in BotFather with `/setprivacy` to let it see all group messages.

- The bot cannot read the user's other Telegram chats, and it cannot act as the user's personal Telegram account.

- Polling with `getUpdates` is not a live push. New messages are only seen when the helper is run.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.

## Reactions

- `python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py setmessagereaction --chat-id <chat_id> --message-id <message_id> --emoji "👍"` calls Bot API `setMessageReaction`. `--big` for big animation, `--clear` removes the bot's reaction.
- Bots can set one reaction per message, from Telegram's allowed emoji set; service messages cannot be reacted to, paid/custom emoji reactions are restricted.
- The woken agent may react alongside a text reply, or reply with only a reaction and no text, like in the Muse app / WhatsApp. Reaction-only replies are recorded in `state/history.jsonl` (direction=out, reaction set, text null) so the daemon stops the typing indicator.
- Verified 2026-12-11: reacted 👍 to the owner's "You do!" message (message_id 52) in Your Group Chat, returned ok true.

## Option buttons

- `sendmessage --chat-id <id> --text "<question>" --options-json '["Label one","Label two"]'` sends an inline keyboard, one button per row, replicating the Muse app options picker. Labels are stored in `state/pending_options.json`; button callback_data is `opt:<id>:<index>` (64-byte limit), and the daemon resolves a tap back to the full label.
- A tap arrives as `update.callback_query`; the daemon queues an inbox entry with kind=callback, text=chosen label, question=original message text, message_id=options message, callback_query_id. The woken agent answers it with `answercallbackquery --callback-query-id <id>`, edits the options message with `editmessagetext ... --clear-buttons` to show the choice and prevent re-taps, then treats the label as that person's reply.
- Anyone in the group can tap; attribute the choice to the tapper. Only allowlisted taps count.
- Added 2026-12-11, test options message sent to Your Group Chat. Verified 2026-12-11: the owner tapped "It works 👍" (update 602515197), daemon queued the callback, the options message (61) was edited to show the choice with buttons cleared, and a follow-up reply was sent (62). Note: `answercallbackquery` returned HTTP 400 for that tap despite a correct-looking payload, so the button spinner may not stop early; editing/clearing still worked.

## Formatting

- Use Telegram HTML formatting, not Markdown (the owner asked 2026-12-11). `sendmessage` and `editmessagetext` default to `--parse-mode HTML`; `--parse-mode none` sends plain text.
- Supported: `<b>`, `<i>`, `<u>`, `<s>`, `<code>`, `<pre>`, `<a href="...">`, `<tg-spoiler>`, `<blockquote>`. Escape literal `&`, `<`, `>` as `&amp;`, `&lt;`, `&gt;`.
- If Telegram rejects the entities, the helper retries once as plain text with tags stripped, so a formatting mistake never loses the message.

## Send a file

- `senddocument --chat-id <id> --file <path> [--caption "<HTML caption>"]` uploads a file as a Telegram document (PDF, pptx, docx, xlsx, zip, code, etc.). `sendphoto` sends an image inline. Multipart upload, Bot API limit 50 MB.
- The woken agent can create documents/decks/spreadsheets with the same tools as the main chat (documents skill at /opt/muse/skills/documents/SKILL.md), build under ~/workspace/, then deliver with senddocument.
- Added 2026-12-11 at the owner's question about pptx/pdf creation; test file sent to Your Group Chat.

## Receiving reactions

- Telegram only sends `message_reaction` updates if the bot is an administrator in the chat AND `message_reaction` is explicitly listed in `allowed_updates`. The daemon requests `message,edited_message,callback_query,message_reaction,message_reaction_count` and queues reaction entries (kind=reaction, added/removed emoji, who, message_id). Reactions set by bots are not reported. Private DMs can never deliver these, because a bot cannot be admin of a 1:1 chat.
- The woken agent usually does not text-reply to a reaction; it records it and only responds if it answers a question or a playful acknowledgement fits.
- Verified setup 2026-12-11: group upgraded to supergroup -1000000000000, bot status administrator, permissions all true, test send succeeded. Reaction receiving test pending the owner reacting to a message.


## Articles / Rich Messages

`sendrichmessage --chat-id ID --html "<h1>...</h1>..."` (or `--markdown`, or `--file article.html/.md`) sends a Telegram Article via Bot API 10.1 `sendRichMessage`: headings, tables, lists, quotes, details, footnotes, up to 32768 chars. Verified in Your Group Chat 2026-12-11 (message_id 92). Use for long/structured replies; short replies stay sendmessage.


## Location and polls

`sendlocation`/`sendvenue` send a map pin / named place. `sendpoll --question --options-json '[...]' [--anonymous] [--multiple] [--quiz --correct-option N]` creates a poll; daemon requests `poll`/`poll_answer` updates and queues vote/results entries; `stoppoll` closes a poll and returns final results. Verified sendvenue+sendpoll in Your Group Chat 2026-12-11 (message_ids 100/101).
