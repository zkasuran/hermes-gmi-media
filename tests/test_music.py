"""gmi-music: three tools over the loopback GMI fake. Nothing here leaves the machine or spends credits."""
import json
from pathlib import Path
import sys

import pytest

from fake_gmi import MEDIA

LYRICS = "[Verse]\nMorning light on the quiet street\n[Chorus]\nWe keep going, one small beat"


@pytest.fixture
def music(plugins, music_fake, tmp_path, monkeypatch):
    module = plugins["music"]
    copy = sys.modules[module.__name__ + ".gmi_media"]     # the plugin's own client: its GmiError is the one it catches
    own = copy.GmiMediaClient(lambda: "test-key-not-real", base_url=music_fake.url, sleep=lambda _: None)
    monkeypatch.setattr(module, "_client", own)
    module.copy = copy
    monkeypatch.setattr(module, "audio_dir", lambda: tmp_path / "audio")
    saved = []

    def download(url, dest, **_):
        Path(dest).write_bytes(MEDIA["audio"])
        saved.append((url, str(dest)))
        return str(dest)

    monkeypatch.setattr(module, "download_audio", download)
    module.saved = saved
    return module


def call(handler, **args):
    return json.loads(handler(args))


def test_register_declares_three_tools_that_need_the_key(plugins):
    seen = {}

    class Context:
        def register_tool(self, name, toolset, schema, handler, **kw):
            seen[name] = (toolset, schema, kw)

    plugins["music"].register(Context())
    assert sorted(seen) == ["gmicloud_music_compose", "gmicloud_music_models", "gmicloud_music_status"]
    for name, (toolset, schema, kw) in seen.items():
        assert toolset == "gmi_music" and schema["name"] == name and kw["requires_env"] == ["GMI_API_KEY"]
        assert callable(kw["check_fn"]) and schema["parameters"]["type"] == "object"
    assert seen["gmicloud_music_compose"][1]["parameters"]["required"] == ["lyrics"]


def test_compose_makes_a_song_with_the_default_model_and_returns_the_file(music, music_fake):
    out = call(music.guarded(music.compose), lyrics=LYRICS, style="Soft acoustic pop", title="Morning")
    post = next(r for r in music_fake.requests if r["method"] == "POST")
    assert post["body"] == {"model": "minimax-music-3.0", "payload": {"lyrics": LYRICS, "prompt": "Soft acoustic pop"}}
    assert out["status"] == "done" and out["model"] == "minimax-music-3.0"
    assert out["file_path"].endswith(".mp3") and "gmi-music_morning_" in out["file_path"]
    assert out["media_tag"] == "MEDIA:" + out["file_path"] and Path(out["file_path"]).read_bytes() == MEDIA["audio"]
    assert "0.15" in out["price"] and out["request_id"]


def test_compose_sends_only_what_it_was_given(music, music_fake):
    call(music.guarded(music.compose), lyrics=LYRICS, format="wav", model="minimax-music-2.5")
    post = next(r for r in music_fake.requests if r["method"] == "POST")
    assert post["body"] == {"model": "minimax-music-2.5", "payload": {"lyrics": LYRICS, "format": "wav"}}


@pytest.mark.parametrize("args, message", [
    ({"lyrics": ""}, "lyrics is required"),
    ({"lyrics": "x" * 3501}, "limit is 3500"),
    ({"lyrics": LYRICS, "style": "y" * 2001}, "limit is 2000"),
    ({"lyrics": LYRICS, "format": "flac"}, "not offered"),
    ({"lyrics": LYRICS, "model": "minimax-tts-speech-2.6-turbo"}, "not an active GMI music model"),
])
def test_a_bad_request_is_refused_before_anything_is_billed(music, music_fake, args, message):
    music_fake.models["minimax-tts-speech-2.6-turbo"] = {"model": "minimax-tts-speech-2.6-turbo", "model_type": "audio",
                                                          "status": "active", "parameters": [{"name": "text"}], "modalities": {}}
    out = call(music.guarded(music.compose), **args)
    assert message in out["error"]
    assert not [r for r in music_fake.requests if r["method"] == "POST"]


def test_a_song_that_is_not_ready_is_handed_back_and_collected_later(music, music_fake, monkeypatch):
    monkeypatch.setattr(music, "COMPOSE_WAIT_S", 0)
    music_fake.immediate = False
    music_fake.poll_replies.append((200, {"request_id": "1", "status": "running"}))
    out = call(music.guarded(music.compose), lyrics=LYRICS)
    assert out["status"] == "pending" and out["request_id"] == "1" and "gmicloud_music_status" in out["next"]
    assert len([r for r in music_fake.requests if r["method"] == "POST"]) == 1
    done = call(music.guarded(music.status), request_id="1", wait_seconds=5)
    assert done["status"] == "done" and Path(done["file_path"]).exists()
    assert len([r for r in music_fake.requests if r["method"] == "POST"]) == 1


def test_status_that_is_still_waiting_stays_pending(music, music_fake):
    ticks = iter(range(0, 1000, 2))
    music._client.monotonic = lambda: next(ticks)     # time moves two seconds per read: the one-second wait ends at once
    music_fake.poll_replies.extend([(200, {"request_id": "9", "status": "running"})] * 5)
    out = call(music.guarded(music.status), request_id="9", wait_seconds=0)
    assert out["status"] == "pending" and out["request_id"] == "9"


def test_a_submit_that_timed_out_but_was_accepted_is_found_not_resubmitted(music, music_fake):
    music_fake.drop_post = True
    out = call(music.guarded(music.compose), lyrics=LYRICS)
    assert out["status"] == "done"
    assert len([r for r in music_fake.requests if r["method"] == "POST"]) == 1
    assert any(r["path"].startswith("/requests?") for r in music_fake.requests)


def test_a_dropped_submit_with_no_matching_job_is_an_error_and_is_not_retried(music, music_fake, monkeypatch):
    music_fake.drop_post = True
    monkeypatch.setattr(music_fake, "listing", [], raising=False)
    original = music_fake.reply

    def reply(method, path, body):
        status, data = original(method, path, body)
        if method == "POST":
            music_fake.listing.clear()
        return status, data

    monkeypatch.setattr(music_fake, "reply", reply)
    out = call(music.guarded(music.compose), lyrics=LYRICS)
    assert "network request failed" in out["error"]
    assert len([r for r in music_fake.requests if r["method"] == "POST"]) == 1


def test_a_failed_job_is_an_error_and_saves_nothing(music, music_fake):
    music_fake.post_replies.append((200, {"id": "7", "status": "queued"}))
    music_fake.poll_replies.append((200, {"request_id": "7", "status": "failed", "error": "content refused"}))
    out = call(music.guarded(music.compose), lyrics=LYRICS)
    assert "content refused" in out["error"] and music.saved == []


def test_models_lists_both_with_the_live_price(music):
    out = call(music.guarded(music.models))
    assert [m["id"] for m in out["models"]] == ["minimax-music-3.0", "minimax-music-2.5"]
    assert all("0.15" in m["price"] and m["formats"] == ["mp3", "wav", "pcm"] for m in out["models"])


def test_without_a_key_the_tools_are_hidden_and_a_call_says_what_to_set(music, monkeypatch):
    monkeypatch.setattr(music, "get_secret_str", lambda name: "")
    assert music.check_available() is False
    fresh = music.copy.GmiMediaClient(lambda: "", base_url="http://127.0.0.1:9", sleep=lambda _: None)
    monkeypatch.setattr(music, "_client", fresh)
    assert "GMI_API_KEY" in call(music.guarded(music.compose), lyrics=LYRICS)["error"]


def test_the_default_falls_back_to_the_next_music_model(music, music_fake):
    del music_fake.models["minimax-music-3.0"]
    out = call(music.guarded(music.compose), lyrics=LYRICS)
    assert out["model"] == "minimax-music-2.5"
