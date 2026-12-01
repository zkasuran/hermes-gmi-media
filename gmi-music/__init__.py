"""GMI Cloud music as three Hermes tools. Songs are billed to the user's GMI account."""
from __future__ import annotations

import datetime
import re
import uuid

from agent.secret_scope import get_secret_str
from hermes_constants import get_hermes_home
from tools.registry import tool_error, tool_result

from .gmi_media import (
    GmiError, GmiMediaClient, audio_extension, download_audio, media_urls, options, parameters, price_text, public_id,
)

TOOLSET = "gmi_music"
MODELS = ("minimax-music-3.0", "minimax-music-2.5")
MAX_LYRICS, MAX_STYLE = 3500, 2000
SUBMIT_WAIT_S = 120      # a music job is accepted only after it ran: the POST itself takes 30 to 60 s
COMPOSE_WAIT_S = 180     # total wait of one compose call; a longer job is handed back as pending
STATUS_WAIT_MAX_S = 120
_client = None


def client():
    global _client
    if _client is None:
        _client = GmiMediaClient(lambda: get_secret_str("GMI_API_KEY"))
    return _client


def check_available():
    try:
        return bool(get_secret_str("GMI_API_KEY"))
    except Exception:
        return False


def audio_dir():
    return get_hermes_home() / "cache" / "generated" / "audio"


def music_model(record):
    """An active audio model of the music family that takes lyrics. Worker count is not required: a music
    model with no warm worker still accepts a job."""
    try:
        return (public_id(record.get("model")) and "music" in record["model"].lower()
                and record.get("status") == "active" and record.get("model_type") == "audio"
                and record.get("model_metadata", {}).get("visibility") != "hidden" and "lyrics" in parameters(record))
    except (TypeError, AttributeError):
        return False


def music_records(model=None):
    """The schemas of the music models: one read per model, never the whole 380-model catalog."""
    c = client()
    ids = [model] if model else [i for i in c.list_model_ids() if "music" in i.lower()]
    records = [c.get_model(i) for i in dict.fromkeys(ids)]
    found = [r for r in records if music_model(r)]
    if model and not found:
        raise GmiError(f"{model} is not an active GMI music model that takes lyrics. Use gmicloud_music_models to list them.", "invalid_request")
    return found


def pick(records, requested):
    if requested:
        return records[0]
    for preferred in MODELS:
        for record in records:
            if record["model"] == preferred:
                return record
    if not records:
        raise GmiError("GMI lists no active music model for this key.", "invalid_request")
    return records[0]


def build_payload(record, lyrics, style, audio_format):
    if not isinstance(lyrics, str) or not lyrics.strip():
        raise GmiError("lyrics is required: write the song's words, with [Verse] and [Chorus] tags if you like.", "invalid_request")
    if len(lyrics) > MAX_LYRICS:
        raise GmiError(f"lyrics is {len(lyrics)} characters; the limit is {MAX_LYRICS}.", "invalid_request")
    if style is not None and len(style) > MAX_STYLE:
        raise GmiError(f"style is {len(style)} characters; the limit is {MAX_STYLE}.", "invalid_request")
    specs = parameters(record)
    payload = {"lyrics": lyrics}
    if style:
        payload["prompt"] = style
    if audio_format:
        allowed = options(specs.get("format", {}))
        if audio_format not in allowed:
            raise GmiError(f"format {audio_format!r} is not offered. Choose one of {allowed}.", "invalid_request")
        payload["format"] = audio_format
    return payload


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "song"


def finish(result, record_model, label, price):
    """Download the finished song and describe it."""
    outcome = result.get("outcome") or {}
    fmt = str(outcome.get("format") or (outcome.get("medias") or [{}])[0].get("format") or "mp3")
    directory = audio_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    target = directory / f"gmi-music_{slug(label)}_{stamp}_{uuid.uuid4().hex[:6]}{audio_extension(fmt) or '.mp3'}"
    path = download_audio(media_urls(result, "audio")[0], target)
    seconds = round(outcome["duration_ms"] / 1000, 1) if isinstance(outcome.get("duration_ms"), (int, float)) else None
    return tool_result({"status": "done", "file_path": path, "media_tag": f"MEDIA:{path}", "model": record_model,
                        "request_id": result["request_id"], "duration_seconds": seconds, "price": price,
                        "next": "Put the media_tag line on its own line in your reply to deliver the song."})


def pending(request_id, model, price):
    return tool_result({"status": "pending", "request_id": request_id, "model": model, "price": price,
                        "next": "The song is still being made and is already billed. Call gmicloud_music_status with this request_id. "
                                "Do not call gmicloud_music_compose again for the same song."})


def guarded(handler):
    def run(args, **_):
        try:
            return handler(args or {})
        except GmiError as exc:
            return tool_error(str(exc))
    return run


def compose(args):
    c = client()
    requested = args.get("model")
    record = pick(music_records(requested), requested)
    payload = build_payload(record, args.get("lyrics"), args.get("style"), args.get("format"))
    price = price_text(record)
    data = c.submit(record["model"], payload, SUBMIT_WAIT_S)
    try:
        result = c.collect(data, COMPOSE_WAIT_S)
    except GmiError as exc:
        if exc.kind != "timeout":
            raise
        return pending(data["request_id"], record["model"], price)
    return finish(result, record["model"], args.get("title") or (args.get("style") or ""), price)


def status(args):
    request_id = args.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip():
        raise GmiError("request_id is required: use the one gmicloud_music_compose returned.", "invalid_request")
    wait = max(0, min(int(args.get("wait_seconds", 60)), STATUS_WAIT_MAX_S))
    try:
        result = client().poll(request_id.strip(), max(wait, 1))
    except GmiError as exc:
        if exc.kind != "timeout":
            raise
        return pending(request_id.strip(), None, None)
    return finish(result, result.get("model"), "", None)


def models(args):
    return tool_result({"models": [
        {"id": r["model"], "price": price_text(r), "parameters": sorted(parameters(r)),
         "formats": options(parameters(r).get("format", {})), "note": str(r.get("brief_description", ""))[:120]}
        for r in music_records()]})


COMPOSE = {
    "name": "gmicloud_music_compose",
    "description": ("Make a song from lyrics with a GMI Cloud MiniMax music model. Takes about a minute. Billed to the user's GMI "
                    "account (about 0.15 USD per song). Put [Verse], [Chorus], [Bridge] tags in the lyrics for structure and a short "
                    "genre, mood and tempo description in style. Returns the file and a media_tag line to put in the reply. If the "
                    "song is not ready in time it returns a request_id: call gmicloud_music_status, never compose again."),
    "parameters": {"type": "object", "properties": {
        "lyrics": {"type": "string", "maxLength": MAX_LYRICS, "description": "The song's words, 1 to 3500 characters."},
        "style": {"type": "string", "maxLength": MAX_STYLE, "description": "Genre, mood, instruments, tempo. Optional."},
        "title": {"type": "string", "description": "Short name used in the file name. Optional."},
        "model": {"type": "string", "description": "A music model id from gmicloud_music_models. Default minimax-music-3.0."},
        "format": {"type": "string", "enum": ["mp3", "wav"], "description": "File format. Default mp3."}},
        "required": ["lyrics"]},
}
STATUS = {
    "name": "gmicloud_music_status",
    "description": "Wait for a song that gmicloud_music_compose reported as pending and download it. Costs nothing extra.",
    "parameters": {"type": "object", "properties": {
        "request_id": {"type": "string", "description": "The request_id from gmicloud_music_compose."},
        "wait_seconds": {"type": "integer", "minimum": 0, "maximum": STATUS_WAIT_MAX_S, "description": "How long to wait. Default 60."}},
        "required": ["request_id"]},
}
MODELS_SCHEMA = {
    "name": "gmicloud_music_models",
    "description": "List the GMI Cloud music models with their live price and options. Free.",
    "parameters": {"type": "object", "properties": {}},
}


def register(ctx):
    for schema, handler, emoji in ((COMPOSE, compose, "🎵"), (STATUS, status, "⏳"), (MODELS_SCHEMA, models, "🎼")):
        ctx.register_tool(schema["name"], TOOLSET, schema, guarded(handler), check_fn=check_available,
                          requires_env=["GMI_API_KEY"], description=schema["description"][:120], emoji=emoji)
