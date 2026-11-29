"""AniWorld Downloader progress for Pixoo Hub.

Shows the series title, episode, queue position and ffmpeg progress of the
download that is currently running. When nothing is being downloaded, the
screen is released.
"""

from __future__ import annotations

import re
import time
from typing import Optional

import requests

from pixoohub.sdk import ActionResult, Plugin, text_width, wrap

AMBER = (255, 180, 0)
CYAN = (0, 255, 255)
GREY = (150, 150, 150)
WHITE = (255, 255, 255)
RED = (255, 70, 50)
TRACK = (40, 40, 40)
GREEN = (0, 255, 100)

# ffmpeg needs a moment to report; a running item without ffmpeg activity for
# this many polls is not shown yet (resolving the stream, skipping existing files).
CONFIRM_POLLS = 2


class DownloaderError(Exception):
    pass


def episode_code(item: dict) -> str:
    url = item.get("current_url") or ""
    s = re.search(r"staffel-(\d+)", url)
    e = re.search(r"episode-(\d+)", url)
    if s and e:
        return f"S{s.group(1).zfill(2)}E{e.group(1).zfill(3)}"
    if "/filme/" in url or re.search(r"film-(\d+)", url):
        m = re.search(r"film-(\d+)", url)
        return f"FILM {m.group(1)}" if m else "FILM"
    return f"EPISODE {str(item.get('current_episode') or 0).zfill(3)}"


def title_lines(title: str, width: int = 60):
    """At most two lines; a cut-off second line ends in '...'."""
    lines = wrap(title, width)
    if len(lines) <= 2:
        return lines
    second = lines[1]
    while second and text_width(second + "...") > width:
        second = second[:-1]
    return [lines[0], second.rstrip() + "..."]


class AniWorld(Plugin):
    interval = 3.0

    def setup(self):
        self.base_url = self.cfg("base_url", "http://localhost:8080").rstrip("/")
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "PixooHub-AniWorld/2"
        if self.cfg("api_key"):
            self.session.headers["X-API-Key"] = self.cfg("api_key")

        self.active_polls = 0
        self.last_seen_active = 0.0
        self.last_frame: Optional[bytes] = None
        self.showing = False

    # ------------------------------------------------------------------ api
    def fetch(self, base_url: Optional[str] = None, session: Optional[requests.Session] = None) -> dict:
        base = (base_url or self.base_url).rstrip("/")
        s = session or self.session
        try:
            # status/limit make newer versions return only the running row;
            # older ones ignore them and return the whole queue
            r = s.get(f"{base}/api/queue", params={"status": "running", "limit": 1}, timeout=5)
        except requests.RequestException as e:
            raise DownloaderError(f"AniWorld Downloader unter {base} nicht erreichbar ({e.__class__.__name__}).") from e
        if r.status_code in (401, 403):
            raise DownloaderError("Der API-Key fehlt oder ist ungültig.")
        if r.status_code == 404:
            raise DownloaderError(f"Unter {base} gibt es keine AniWorld-Downloader-API.")
        if not r.ok:
            raise DownloaderError(f"Der Downloader antwortet mit HTTP {r.status_code}.")
        try:
            return r.json()
        except ValueError as e:
            raise DownloaderError("Die Antwort ist kein JSON – stimmt die Adresse?") from e

    @staticmethod
    def running_item(data: dict) -> Optional[dict]:
        return next((i for i in data.get("items") or [] if i.get("status") == "running"), None)

    # ----------------------------------------------------------------- loop
    def tick(self):
        interval = max(2, self.cfg("update_interval", 3, int))
        now = time.time()
        try:
            data = self.fetch()
        except DownloaderError as e:
            self._hide(str(e), "warn")
            return max(interval, 15)

        item = self.running_item(data)
        progress = data.get("ffmpeg_progress") or {}
        captcha = bool(item and item.get("captcha_url"))
        # 'active' only exists in newer versions; there a running item without
        # ffmpeg activity is still resolving the stream
        active = bool(item) and (progress.get("active", True) or captcha)

        if active:
            self.active_polls += 1
            self.last_seen_active = now
            if self.active_polls >= CONFIRM_POLLS or self.showing:
                self._draw(item, progress, captcha)
            else:
                self.status(f"Startet: {item.get('title', '')} …")
        else:
            self.active_polls = 0
            hold = self.cfg("hold_seconds", 20, float)
            if self.showing and item and now - self.last_seen_active < hold:
                self.status("Wartet auf die nächste Folge …")
            else:
                self._hide("Gerade läuft kein Download.")
        return interval

    def _hide(self, why: str, level: str = "info") -> None:
        if self.showing:
            self.release()
            self.showing = False
            self.last_frame = None
        self.active_polls = 0
        self.status(why, level)

    # ------------------------------------------------------------- drawing
    def render(self, item: dict, progress: dict, captcha: bool = False):
        img = self.canvas()
        title = item.get("title") or "Download"
        lines = title_lines(title)
        self.text(img, lines[0], (2, 2), AMBER)
        if len(lines) > 1:
            self.text(img, lines[1], (2, 10), AMBER)

        self.text(img, episode_code(item), (2, 22), CYAN)
        cur, total = item.get("current_episode"), item.get("total_episodes")
        if cur is not None and total:
            self.text(img, f"EP {cur}/{total}", (2, 34), GREY)

        if captcha:
            self.text(img, "Captcha lösen", (2, 46), RED)
            return img

        percent = max(0.0, min(100.0, float(progress.get("percent") or 0.0)))
        self.text(img, f"{int(percent)}%", (2, 46), WHITE)
        bandwidth = (progress.get("bandwidth") or "").strip()
        if bandwidth:
            self.text(img, bandwidth, (62 - text_width(bandwidth), 46), WHITE)

        px = img.load()
        filled = int(percent / 100 * 60)
        for y in range(54, 57):
            for x in range(2, 62):
                px[x, y] = GREEN if x - 2 < filled else TRACK
        return img

    def _draw(self, item: dict, progress: dict, captcha: bool) -> None:
        img = self.render(item, progress, captcha)
        data = img.tobytes()
        if data != self.last_frame or not self.showing:
            self.show(img)
            self.last_frame = data
            self.showing = True
        pct = "Captcha wartet" if captcha else f"{int(float(progress.get('percent') or 0))}%"
        self.status(f"{item.get('title', '')} · {episode_code(item)} · {pct}")

    # -------------------------------------------------------------- actions
    def on_action(self, name, values):
        if name != "check":
            return super().on_action(name, values)
        s = requests.Session()
        if values.get("api_key"):
            s.headers["X-API-Key"] = values["api_key"]
        try:
            data = self.fetch(values.get("base_url") or self.base_url, s)
        except DownloaderError as e:
            return ActionResult(str(e), ok=False)
        item = self.running_item(data)
        if item:
            return ActionResult(f"Verbindung klappt. Läuft gerade: {item.get('title')} ({episode_code(item)}).")
        return ActionResult("Verbindung klappt. Gerade läuft kein Download.")
