"""Manual live check of gmi-music. Spends about 0.15 USD (one song). Never run by the tests.

    GMI_API_KEY=... python scripts/live_check_music.py
"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def load():
    spec = importlib.util.spec_from_file_location("music_live_check", ROOT / "gmi-music/__init__.py",
                                                  submodule_search_locations=[str(ROOT / "gmi-music")])
    module = importlib.util.module_from_spec(spec)
    sys.modules["music_live_check"] = module
    spec.loader.exec_module(module)
    return module


def main():
    music = load()
    print("models:", [(m["id"], m["price"]) for m in json.loads(music.models({}))["models"]])
    out = Path(tempfile.mkdtemp(prefix="gmi-music-live-"))
    music.audio_dir = lambda: out
    start = time.time()
    result = json.loads(music.guarded(music.compose)({
        "lyrics": "[Verse]\nMorning light on the quiet street\n[Chorus]\nWe keep going, one small beat",
        "style": "Soft acoustic pop, warm, 70 bpm", "title": "live check"}))
    print("compose:", {k: v for k, v in result.items() if k != "next"}, f"in {time.time() - start:.0f} s")
    path = result.get("file_path")
    if path:
        print("file:", Path(path).stat().st_size, "bytes, starts", Path(path).read_bytes()[:3])


if __name__ == "__main__":
    main()
