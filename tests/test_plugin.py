"""PYTHONPATH=../Pixoo64-Marketplace pytest"""

import base64
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("aniworld_plugin", ROOT / "plugin.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

DEFAULTS = {f["name"]: f["default"] for f in json.loads((ROOT / "plugin.json").read_text())["settings"]
            if "default" in f}

RUNNING = {
    "id": 1, "title": "Frieren: Beyond Journey’s End", "status": "running",
    "current_episode": 3, "total_episodes": 28, "captcha_url": None,
    "current_url": "https://aniworld.to/anime/stream/frieren/staffel-1/episode-3",
}


class Downloader:
    """Fake AniWorld Downloader: GET /api/queue with X-API-Key."""

    def __init__(self):
        self.items = []
        self.progress = {"percent": 0.0, "bandwidth": "", "active": False}
        self.key = "awd_test"
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(self.path)
                if self.headers.get("X-API-Key") != outer.key:
                    self.send_response(401); self.end_headers(); return
                if not self.path.startswith("/api/queue"):
                    self.send_response(404); self.end_headers(); return
                body = json.dumps({"items": outer.items, "ffmpeg_progress": outer.progress}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


class Bridge:
    def __init__(self):
        self.stop_event = threading.Event()
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)

    def screen(self):
        return next((m for m in reversed(self.sent) if m["type"] in ("frame", "release")), None)

    def status(self):
        return next((m for m in reversed(self.sent) if m["type"] == "status"), None)


@pytest.fixture
def setup(tmp_path):
    d = Downloader()
    bridge = Bridge()
    p = mod.AniWorld("aniworld", dict(DEFAULTS, base_url=d.url + "/", api_key=d.key), str(tmp_path), bridge)
    p.setup()
    yield p, bridge, d
    d.server.shutdown()


def test_idle(setup):
    p, bridge, d = setup
    p.tick()
    assert bridge.screen() is None
    assert bridge.status()["text"] == "Gerade läuft kein Download."
    assert "status=running" in d.requests[0]


def test_shows_after_confirmation_and_releases(setup):
    p, bridge, d = setup
    d.items = [RUNNING]
    d.progress = {"percent": 41.7, "bandwidth": "2.4 MB/s", "active": True}
    p.tick()
    assert bridge.screen() is None            # first poll: not confirmed yet
    p.tick()
    assert bridge.screen()["type"] == "frame"
    assert "S01E003" in bridge.status()["text"]

    d.items = []
    p.tick()
    assert bridge.screen()["type"] == "release"


def test_hold_between_episodes(setup):
    p, bridge, d = setup
    d.items = [RUNNING]
    d.progress = {"percent": 99.0, "bandwidth": "1 MB/s", "active": True}
    p.tick(); p.tick()
    assert bridge.screen()["type"] == "frame"
    d.progress = {"percent": 0.0, "bandwidth": "", "active": False}   # resolving next stream
    p.tick()
    assert bridge.screen()["type"] == "frame"
    assert "nächste Folge" in bridge.status()["text"]
    p.last_seen_active -= 60
    p.tick()
    assert bridge.screen()["type"] == "release"


def test_captcha_is_shown(setup):
    p, bridge, d = setup
    d.items = [dict(RUNNING, captcha_url="https://x")]
    d.progress = {"active": False}
    p.tick(); p.tick()
    assert bridge.screen()["type"] == "frame"
    assert "Captcha" in bridge.status()["text"]


def test_old_downloader_without_active_flag(setup):
    p, bridge, d = setup
    d.items = [dict(RUNNING, status="queued"), RUNNING]
    d.progress = {"percent": 10.0, "bandwidth": "1 MB/s"}
    p.tick(); p.tick()
    assert bridge.screen()["type"] == "frame"


def test_progress_bar_pixels(setup):
    p, _, _ = setup
    img = p.render(RUNNING, {"percent": 50.0, "bandwidth": "2.4 MB/s"})
    px = img.load()
    assert px[2, 55] == mod.GREEN and px[31, 55] == mod.GREEN
    assert px[32, 55] == mod.TRACK and px[61, 55] == mod.TRACK
    assert px[62, 55] == (0, 0, 0)


def test_errors_are_reported(setup):
    p, bridge, d = setup
    d.key = "other"
    p.tick()
    assert bridge.status()["level"] == "warn" and "API-Key" in bridge.status()["text"]
    p.base_url = "http://127.0.0.1:1"
    p.tick()
    assert "nicht erreichbar" in bridge.status()["text"]


def test_check_action(setup):
    p, _, d = setup
    assert p.on_action("check", {"base_url": d.url, "api_key": d.key})["ok"]
    r = p.on_action("check", {"base_url": d.url, "api_key": "wrong"})
    assert not r["ok"] and "API-Key" in r["message"]


def test_episode_code_and_titles():
    assert mod.episode_code(RUNNING) == "S01E003"
    assert mod.episode_code({"current_url": "https://aniworld.to/anime/stream/x/filme/film-2"}) == "FILM 2"
    assert mod.episode_code({"current_episode": 7}) == "EPISODE 007"
    lines = mod.title_lines("The Most Heretical Last Boss Queen: From Villainess to Savior")
    assert len(lines) == 2 and lines[1].endswith("...") and mod.text_width(lines[1]) <= 60
