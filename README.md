# AniWorld Downloader for Pixoo Hub

Shows the download that is currently running in
[AniWorld Downloader](https://github.com/Yezun-hikari/AniWorld-Downloader) on your Pixoo 64:
series title, episode (`S01E003`), position in the series (`EP 3/28`), progress and bandwidth.
When nothing is downloading, the display is released. If the downloader waits for a
captcha, the display says so.

Requires Pixoo Hub 2.

## Setup

- **Adresse** — URL of the downloader, e.g. `http://192.168.1.20:8080`. If the hub runs in
  Docker, `localhost` is the hub's own container; use the host's IP or the downloader's
  container name on a shared Docker network.
- **API-Key** — create one in the downloader under API keys. A `read` key is enough.

**Verbindung testen** checks address and key and tells you what is downloading.

## Behaviour

- A download is shown once ffmpeg reports progress on two consecutive polls, so items
  that are only resolved or skipped don't flash up.
- Between two episodes the downloader resolves the next stream; the display keeps the last
  frame for *Zwischen zwei Folgen weiter anzeigen* seconds (default 20) instead of turning
  off and on again.
- Only the running queue row is requested (`/api/queue?status=running&limit=1`), not the
  whole queue. Older downloader versions without paging still work.

## Development

```bash
PYTHONPATH=../Pixoo64-Marketplace python -m pytest
```
