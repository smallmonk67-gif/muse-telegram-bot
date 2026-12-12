#!/usr/bin/env python3
"""Telegram Bot API helper for custom.telegram.

Calls https://api.telegram.org/bot<token>/<method> with the token
supplied only through the registered credential surrogate.
Never put a token in this file, in arguments, or in logs.

Usage:
  python3 telegram.py getme
  python3 telegram.py getupdates [--offset N] [--timeout SECONDS]
  python3 telegram.py sendmessage --chat-id ID --text "hello" [--options-json '["Yes","No"]']
  python3 telegram.py answercallbackquery --callback-query-id ID [--text "ok"]
  python3 telegram.py editmessagetext --chat-id ID --message-id ID --text "new" [--clear-buttons]
  python3 telegram.py sendchataction --chat-id ID [--action typing]
  python3 telegram.py setmessagereaction --chat-id ID --message-id ID --emoji "👍" [--big]
  python3 telegram.py setmessagereaction --chat-id ID --message-id ID --clear
  python3 telegram.py getchat --chat-id ID
  python3 telegram.py getfile --file-id ID
  python3 telegram.py download --file-id ID --out /path/to/file.jpg
  python3 telegram.py senddocument --chat-id ID --file /path/to/file.pdf [--caption "..."]
  python3 telegram.py sendphoto --chat-id ID --file /path/to/photo.jpg [--caption "..."]
"""
import argparse
import hashlib
import mimetypes
import uuid
import json
import time
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry, read_json_response

ALLOWED_HOSTS = ["api.telegram.org"]
CREDENTIAL = "custom.telegram"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, payload=None):
    # Insert the surrogate unquoted. url_with_surrogate_path_segment
    # percent-encodes the colon in the surrogate, which breaks the
    # authd swap for Telegram, so build the URL directly here.
    # The surrogate is a placeholder, never the real token.
    entry = dynamic_credential_entry(CREDENTIAL, "access_token")
    surrogate = str(entry["surrogate"]).strip()
    url = f"https://api.telegram.org/bot{surrogate}/{method}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"Telegram {method} HTTP {e.code}: {body}") from None


def call_with_format_fallback(method, payload):
    """Call with parse_mode (HTML by default); if Telegram rejects the
    entities, retry once as plain text with tags stripped, so a formatting
    mistake never loses the message."""
    try:
        result = call(method, payload)
        if result.get("ok"):
            return result
        raise RuntimeError(str(result))
    except Exception:
        if "parse_mode" not in payload:
            raise
        plain = dict(payload)
        plain.pop("parse_mode", None)
        plain["text"] = re.sub(r"</?[a-zA-Z][^>]*>", "", plain.get("text", ""))
        plain["text"] = (plain["text"].replace("&lt;", "<").replace("&gt;", ">")
                         .replace("&amp;", "&"))
        return call(method, plain)


def upload_file(method, chat_id, file_path, field, caption=None):
    """Multipart upload (sendDocument/sendPhoto). Bot API upload limit 50 MB."""
    entry = dynamic_credential_entry(CREDENTIAL, "access_token")
    surrogate = str(entry["surrogate"]).strip()
    url = f"https://api.telegram.org/bot{surrogate}/{method}"
    boundary = uuid.uuid4().hex
    filename = os.path.basename(file_path)
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts = []
    def field_part(name, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{name}"\r\n\r\n{value}\r\n').encode()
    parts.append(field_part("chat_id", str(chat_id)))
    if caption:
        parts.append(field_part("caption", caption))
        parts.append(field_part("parse_mode", "HTML"))
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; "
                  f'name="{field}"; filename="{filename}"\r\n'
                  f"Content-Type: {mime}\r\n\r\n").encode())
    with open(file_path, "rb") as f:
        parts.append(f.read())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    data = b"".join(parts)
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=120) as response:
        return read_json_response(response)


def download_file(file_id, out_path):
    """Resolve a Telegram file_id with getFile, then download it.

    Returns a dict with the Telegram file_path, local out_path and size.
    The surrogate is inserted unquoted into the file URL, same as the API URL.
    """
    result = call("getFile", {"file_id": file_id})
    if not result.get("ok"):
        raise RuntimeError(f"getFile failed: {result}")
    file_path = result["result"]["file_path"]
    entry = dynamic_credential_entry(CREDENTIAL, "access_token")
    surrogate = str(entry["surrogate"]).strip()
    url = f"https://api.telegram.org/file/bot{surrogate}/{file_path}"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    request = urllib.request.Request(url, method="GET")
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
        data = response.read()
    with open(out_path, "wb") as f:
        f.write(data)
    return {
        "ok": True,
        "file_id": file_id,
        "file_path": file_path,
        "out_path": out_path,
        "size_bytes": len(data),
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("getme")

    p = sub.add_parser("getupdates")
    p.add_argument("--offset", type=int, default=None)
    p.add_argument("--timeout", type=int, default=0)
    p.add_argument("--allowed-updates", default=None,
                   help="comma-separated update types, e.g. message,callback_query,message_reaction")

    p = sub.add_parser("sendmessage")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--reply-to", type=int, default=None)
    p.add_argument("--parse-mode", default="HTML",
                   choices=["HTML", "MarkdownV2", "none"])
    p.add_argument("--options-json", default=None,
                   help='JSON list of option labels, shown as inline buttons, one per row')

    p = sub.add_parser("sendrichmessage")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--html", default=None, help="Rich HTML article content")
    p.add_argument("--markdown", default=None, help="Rich Markdown article content")
    p.add_argument("--file", default=None, help="read article content from file")
    p.add_argument("--reply-to", type=int, default=None)

    p = sub.add_parser("sendstream")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--file", required=True, help="file with full reply text/HTML")
    p.add_argument("--delay", type=float, default=1.0)
    p.add_argument("--reply-to", type=int, default=None)

    p = sub.add_parser("sendlocation")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--latitude", type=float, required=True)
    p.add_argument("--longitude", type=float, required=True)
    p.add_argument("--live-period", type=int, default=None)

    p = sub.add_parser("sendvenue")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--latitude", type=float, required=True)
    p.add_argument("--longitude", type=float, required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--address", required=True)

    p = sub.add_parser("sendpoll")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--question", required=True)
    p.add_argument("--options-json", required=True, help='JSON list of 2-10 option labels')
    p.add_argument("--anonymous", action="store_true")
    p.add_argument("--multiple", action="store_true", help="allow multiple answers")
    p.add_argument("--quiz", action="store_true")
    p.add_argument("--correct-option", type=int, default=None, help="quiz correct option index")
    p.add_argument("--explanation", default=None)

    p = sub.add_parser("stoppoll")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--message-id", type=int, required=True)

    p = sub.add_parser("answercallbackquery")
    p.add_argument("--callback-query-id", required=True)
    p.add_argument("--text", default=None)

    p = sub.add_parser("editmessagetext")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--message-id", type=int, required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--clear-buttons", action="store_true")
    p.add_argument("--parse-mode", default="HTML",
                   choices=["HTML", "MarkdownV2", "none"])

    p = sub.add_parser("sendchataction")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--action", default="typing",
                   choices=["typing", "upload_photo", "record_video", "upload_video",
                            "record_voice", "upload_voice", "upload_document",
                            "choose_sticker", "find_location", "record_video_note",
                            "upload_video_note"])

    p = sub.add_parser("setmessagereaction")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--message-id", type=int, required=True)
    p.add_argument("--emoji", default=None)
    p.add_argument("--big", action="store_true")
    p.add_argument("--clear", action="store_true")

    p = sub.add_parser("getchatmember")
    p.add_argument("--chat-id", required=True)
    p.add_argument("--user-id", required=True)

    p = sub.add_parser("getchat")
    p.add_argument("--chat-id", required=True)

    p = sub.add_parser("getfile")
    p.add_argument("--file-id", required=True)

    for name in ("senddocument", "sendphoto", "sendvideo", "sendaudio", "sendvoice"):
        p = sub.add_parser(name)
        p.add_argument("--chat-id", required=True)
        p.add_argument("--file", required=True)
        p.add_argument("--caption", default=None)

    p = sub.add_parser("download")
    p.add_argument("--file-id", required=True)
    p.add_argument("--out", required=True)

    args = parser.parse_args()

    if args.command == "getme":
        result = call("getMe")
    elif args.command == "getupdates":
        payload = {}
        if args.offset is not None:
            payload["offset"] = args.offset
        if args.timeout:
            payload["timeout"] = args.timeout
        if args.allowed_updates:
            payload["allowed_updates"] = args.allowed_updates.split(",")
        result = call("getUpdates", payload)
    elif args.command == "sendmessage":
        payload = {"chat_id": args.chat_id, "text": args.text}
        if args.parse_mode != "none":
            payload["parse_mode"] = args.parse_mode
        if args.reply_to is not None:
            payload["reply_to_message_id"] = args.reply_to
        if args.options_json:
            # Inline keyboard buttons, like the Muse app options picker.
            # callback_data is limited to 64 bytes, so labels are stored in
            # state/pending_options.json and the button carries opt:<id>:<idx>;
            # the daemon resolves a tap back to the full label.
            options = json.loads(args.options_json)
            opt_id = hashlib.sha1(
                f"{args.chat_id}:{time.time()}:{args.text}".encode()).hexdigest()[:8]
            state_dir = os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), "state")
            os.makedirs(state_dir, exist_ok=True)
            pending_path = os.path.join(state_dir, "pending_options.json")
            try:
                with open(pending_path) as f:
                    pending = json.load(f)
            except Exception:
                pending = {}
            pending[opt_id] = {"chat_id": args.chat_id, "question": args.text,
                               "options": options, "created": int(time.time())}
            with open(pending_path, "w") as f:
                json.dump(pending, f, ensure_ascii=False)
            payload["reply_markup"] = {"inline_keyboard": [
                [{"text": label, "callback_data": f"opt:{opt_id}:{i}"}]
                for i, label in enumerate(options)]}
        result = call_with_format_fallback("sendMessage", payload)
    elif args.command == "sendrichmessage":
        # Telegram "Article" / Rich Messages (Bot API 10.1): headings,
        # tables, lists, quotes, details, footnotes, up to 32768 chars.
        content = args.html or args.markdown
        kind = "html" if args.html else "markdown"
        if args.file:
            content = open(args.file).read()
            kind = "markdown" if args.file.endswith((".md", ".markdown")) else "html"
        if not content:
            parser.error("sendrichmessage needs --html, --markdown, or --file")
        payload = {"chat_id": args.chat_id, "rich_message": {kind: content}}
        if args.reply_to is not None:
            payload["reply_to_message_id"] = args.reply_to
        result = call("sendRichMessage", payload)
    elif args.command == "sendstream":
        # Simulated streaming: send first chunk, edit appending chunk by
        # chunk so the reply appears line by line, final edit is full text.
        full = open(args.file).read().strip()
        chunks = [c for c in re.split(r"(?<=\n)", full) if c.strip()]
        while len(chunks) > 15:  # cap edits, merge pairs
            chunks = [chunks[i] + (chunks[i+1] if i+1 < len(chunks) else "")
                      for i in range(0, len(chunks), 2)]
        if len(chunks) < 2:
            chunks = [full[i:i+120] for i in range(0, len(full), 120)]
        plain = lambda t: re.sub(r"<[^>]+>", "", t)
        first = plain(chunks[0]).strip() or "…"
        payload = {"chat_id": args.chat_id, "text": first}
        if args.reply_to:
            payload["reply_to_message_id"] = args.reply_to
        result = call("sendMessage", payload)
        mid = result["result"]["message_id"]
        shown = chunks[0]
        for chunk in chunks[1:]:
            time.sleep(args.delay)
            shown += chunk
            try:
                call("editMessageText", {"chat_id": args.chat_id,
                                         "message_id": mid,
                                         "text": plain(shown).strip()})
            except Exception:
                pass
        time.sleep(args.delay)
        try:
            call("editMessageText", {"chat_id": args.chat_id,
                                     "message_id": mid, "text": full,
                                     "parse_mode": "HTML"})
        except Exception:
            call("editMessageText", {"chat_id": args.chat_id,
                                     "message_id": mid, "text": plain(full)})
    elif args.command == "sendlocation":
        payload = {"chat_id": args.chat_id, "latitude": args.latitude,
                   "longitude": args.longitude}
        if args.live_period:
            payload["live_period"] = args.live_period
        result = call("sendLocation", payload)
    elif args.command == "sendvenue":
        result = call("sendVenue", {"chat_id": args.chat_id,
                                    "latitude": args.latitude,
                                    "longitude": args.longitude,
                                    "title": args.title, "address": args.address})
    elif args.command == "sendpoll":
        options = [{"text": str(o)[:100]} for o in json.loads(args.options_json)]
        payload = {"chat_id": args.chat_id, "question": args.question[:300],
                   "options": options, "is_anonymous": bool(args.anonymous),
                   "allows_multiple_answers": bool(args.multiple)}
        if args.quiz:
            payload["type"] = "quiz"
            if args.correct_option is not None:
                payload["correct_option_id"] = args.correct_option
            if args.explanation:
                payload["explanation"] = args.explanation[:200]
        result = call("sendPoll", payload)
    elif args.command == "stoppoll":
        result = call("stopPoll", {"chat_id": args.chat_id,
                                   "message_id": args.message_id})
    elif args.command == "answercallbackquery":
        payload = {"callback_query_id": args.callback_query_id}
        if args.text:
            payload["text"] = args.text
        result = call("answerCallbackQuery", payload)
    elif args.command == "editmessagetext":
        payload = {"chat_id": args.chat_id, "message_id": args.message_id,
                   "text": args.text}
        if args.parse_mode != "none":
            payload["parse_mode"] = args.parse_mode
        if args.clear_buttons:
            payload["reply_markup"] = {"inline_keyboard": []}
        result = call_with_format_fallback("editMessageText", payload)
    elif args.command == "sendchataction":
        # Typing indicator lasts ~5 seconds in Telegram clients;
        # repeat every ~4 seconds to keep it showing.
        result = call("sendChatAction", {"chat_id": args.chat_id, "action": args.action})
    elif args.command == "setmessagereaction":
        # Bots can set up to one reaction per message, from Telegram's
        # allowed emoji set. Empty reaction list clears the bot's reaction.
        if args.clear:
            reaction = []
        elif args.emoji:
            reaction = [{"type": "emoji", "emoji": args.emoji}]
        else:
            parser.error("setmessagereaction needs --emoji or --clear")
        payload = {"chat_id": args.chat_id, "message_id": args.message_id,
                   "reaction": reaction}
        if args.big:
            payload["is_big"] = True
        result = call("setMessageReaction", payload)
    elif args.command == "getchatmember":
        result = call("getChatMember", {"chat_id": args.chat_id, "user_id": args.user_id})
    elif args.command == "getchat":
        result = call("getChat", {"chat_id": args.chat_id})
    elif args.command == "getfile":
        result = call("getFile", {"file_id": args.file_id})
    elif args.command == "senddocument":
        result = upload_file("sendDocument", args.chat_id, args.file,
                             "document", args.caption)
    elif args.command == "sendphoto":
        result = upload_file("sendPhoto", args.chat_id, args.file,
                             "photo", args.caption)
    elif args.command == "sendvideo":
        result = upload_file("sendVideo", args.chat_id, args.file,
                             "video", args.caption)
    elif args.command == "sendaudio":
        result = upload_file("sendAudio", args.chat_id, args.file,
                             "audio", args.caption)
    elif args.command == "sendvoice":
        result = upload_file("sendVoice", args.chat_id, args.file,
                             "voice", args.caption)
    elif args.command == "download":
        result = download_file(args.file_id, args.out)
    else:
        parser.error("unknown command")

    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result.get("ok"):
        sys.exit(1)


if __name__ == "__main__":
    main()
