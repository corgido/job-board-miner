"""What every reader shares: polite fetching, the one shape of a role, and the text helpers.

Readers call `common.fetch` and `common._json`, never a copy of them, so the tests can replace `fetch` in one place.
"""
import datetime as dt
import html
import json
import os
import random
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

AGENT = os.environ.get("BOARDS_READER_NAME") or "public-boards-reader/1.0"

# --- Polite reading ----------------------------------------------------------
# Many copies of this program read the same boards. Every copy waits between two requests to one host, varies its
# pauses a little, keeps a Retry-After, and leaves a host alone after two refusals. Keep it so: a host that is
# hammered closes its feed to everyone.

MIN_INTERVAL = 0.5   # seconds between two requests to one host
JITTER = 0.5         # a pause is made up to this share longer, at random
REFUSALS_TO_STOP = 2
MAX_RETRY_AFTER = 60

_guard = threading.Lock()
_locks, _last, _refusals = {}, {}, {}


class BoardError(Exception):
    pass


class Skipped(BoardError):
    """Not asked at all: the host refused twice in this run. Says nothing about the board."""


def _pace(host):
    with _guard:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        wait = _last.get(host, 0) + MIN_INTERVAL * (1 + random.uniform(0, JITTER)) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()


def fetch(url, retries=2):
    """The body of a public URL, as bytes. Raises BoardError on a failure."""
    host = urllib.parse.urlsplit(url).netloc
    if _refusals.get(host, 0) >= REFUSALS_TO_STOP:
        raise Skipped(f"not asked: {host} refused twice in this run")
    for attempt in range(retries + 1):
        _pace(host)
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            try:
                asked = float(e.headers.get("Retry-After")) if e.headers else 0.0
            except (TypeError, ValueError):
                asked = 0.0
            if e.code in (429, 500, 502, 503, 504) and attempt < retries and asked <= MAX_RETRY_AFTER:
                time.sleep(max(asked, 2 * 2 ** attempt) * (1 + random.uniform(0, JITTER)))
                continue
            if e.code in (403, 429):
                with _guard:
                    _refusals[host] = _refusals.get(host, 0) + 1
            raise BoardError(f"HTTP {e.code} for {url}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries:
                time.sleep(2 * 2 ** attempt)
                continue
            raise BoardError(f"{e} for {url}") from None
    raise BoardError(f"no answer from {url}")


def _json(url):
    try:
        return json.loads(fetch(url))
    except ValueError:
        raise BoardError(f"not JSON: {url}") from None


# --- Text --------------------------------------------------------------------

_BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section"}


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def tidy(s):
    s = unicodedata.normalize("NFC", s or "").replace(" ", " ").replace("​", "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    out = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def text_of(markup):
    if not markup:
        return ""
    p = _Strip()
    p.feed(html.unescape(markup) if "&lt;" in markup else markup)
    p.close()
    return tidy("".join(p.out))


# --- One shape for every board -----------------------------------------------

def _date(s):
    if not s:
        return ""
    if isinstance(s, (int, float)):
        return dt.datetime.fromtimestamp(s / 1000, dt.timezone.utc).date().isoformat()
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(s))
    return m.group(0) if m else ""


def _workplace(v):
    v = str(v or "").lower()
    return "hybrid" if "hybrid" in v else "remote" if "remote" in v else "on-site" if ("site" in v or "office" in v) else ""


def role(system, slug, job_id, title, places, workplace, url, posted, pay="", text="", detail=""):
    seen, kept = set(), []
    for p in places:
        p = tidy(str(p or ""))
        if p and p.lower() not in seen:
            seen.add(p.lower())
            kept.append(p)
    return {"id": f"{system}/{slug}/{job_id}", "title": tidy(title or ""), "places": kept,
            "workplace": _workplace(workplace), "url": url or "", "posted": posted, "pay": tidy(pay or ""),
            "text": text, "detail": detail}
