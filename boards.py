#!/usr/bin/env python3
"""Read public company job boards from boards.csv, filter the roles, and print one line for each.

Standard library only. Python 3.9 or later. Each request sends this program's name and the board's address, and
nothing about the person who runs it. Run `python3 boards.py --help`.

    python3 boards.py find --title "solutions engineer|forward deployed" --place "germany|remote"
    python3 boards.py find --title "customer success" --place "berlin" --new
    python3 boards.py show greenhouse/acme/123456
    python3 boards.py refresh
    python3 boards.py smoke

The six systems: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee and Personio. Each offers a public feed with no
key and no login.
"""
import argparse
import concurrent.futures
import csv
import datetime as dt
import html
import json
import os
import random
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
BOARDS = os.path.join(HERE, "boards.csv")
CACHE = os.path.join(HERE, ".cache")
SEEN = os.path.join(HERE, "seen.txt")
SYSTEMS = ("greenhouse", "lever", "ashby", "smartrecruiters", "recruitee", "personio")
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
        raise BoardError(f"not asked: {host} refused twice in this run")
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


def greenhouse(slug):
    data = _json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
    out = []
    for j in data.get("jobs", []):
        name = (j.get("location") or {}).get("name") or ""
        places = [p for p in re.split(r"\s*[|;]\s*", name) if p]
        offices = [o.get("name") or o.get("location") for o in j.get("offices") or []]
        workplace = name if not places else ""
        for m in j.get("metadata") or []:
            if any(w in str(m.get("name", "")).lower() for w in ("location type", "workplace")):
                workplace = m.get("value") if isinstance(m.get("value"), str) else workplace
        out.append(role("greenhouse", slug, j["id"], j.get("title"), places + offices, workplace or name,
                        j.get("absolute_url"), _date(j.get("first_published") or j.get("updated_at")),
                        text=text_of(j.get("content"))))
    return out


def lever(slug):
    data, err = None, None
    for host in ("api.lever.co", "api.eu.lever.co"):   # a board lives on one of the two
        try:
            data = _json(f"https://{host}/v0/postings/{slug}?mode=json")
            break
        except BoardError as e:
            err = e
    if not isinstance(data, list):
        raise err or BoardError(f"lever: unexpected answer for {slug}")
    out = []
    for j in data:
        cat = j.get("categories") or {}
        parts = [j.get("descriptionPlain") or text_of(j.get("description"))]
        for block in j.get("lists") or []:
            parts.append((block.get("text") or "") + "\n" + text_of(block.get("content")))
        parts.append(j.get("additionalPlain") or text_of(j.get("additional")))
        band = j.get("salaryRange") or {}
        pay = f"{band.get('min')} - {band.get('max')} {band.get('currency', '')}" if band.get("min") else ""
        out.append(role("lever", slug, j["id"], j.get("text"), cat.get("allLocations") or [cat.get("location")],
                        j.get("workplaceType"), j.get("hostedUrl"), _date(j.get("createdAt")), pay,
                        text=tidy("\n\n".join(p for p in parts if p))))
    return out


def ashby(slug):
    data = _json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        places = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        comp = j.get("compensation") or {}
        out.append(role("ashby", slug, j["id"], j.get("title"), places, j.get("workplaceType"), j.get("jobUrl"),
                        _date(j.get("publishedAt")), comp.get("compensationTierSummary") or "",
                        text=tidy(j.get("descriptionPlain") or text_of(j.get("descriptionHtml")))))
    return out


def smartrecruiters(slug):
    out, offset = [], 0
    while True:
        data = _json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}")
        content = data.get("content") or []
        for j in content:
            loc = j.get("location") or {}
            name = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
            workplace = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else ""
            out.append(role("smartrecruiters", slug, j["id"], j.get("name"), [name], workplace,
                            f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", _date(j.get("releasedDate")),
                            detail=j.get("ref") or ""))
        offset += len(content)
        if not content or offset >= int(data.get("totalFound") or 0):
            return out   # an unknown company also answers with no roles


def _smartrecruiters_text(r):
    data = _json(r["detail"])
    sections = (data.get("jobAd") or {}).get("sections") or {}
    parts = [(s.get("title") or "") + "\n" + text_of(s.get("text"))
             for s in (sections.get(k) or {} for k in ("companyDescription", "jobDescription", "qualifications",
                                                        "additionalInformation")) if s.get("text")]
    return tidy("\n\n".join(parts))


def recruitee(slug):
    data = _json(f"https://{slug}.recruitee.com/api/offers/")
    out = []
    for j in data.get("offers", []):
        if j.get("status") and j["status"] != "published":
            continue
        places = [j.get("location")] if j.get("location") else []
        places += [", ".join(x for x in (p.get("city"), p.get("country")) if x) for p in j.get("locations") or []]
        workplace = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "on-site" if j.get("on_site") else ""
        band = j.get("salary") or {}
        pay = f"{band.get('min')} - {band.get('max')} {band.get('currency', '')}" if isinstance(band, dict) and band.get("min") else ""
        text = "\n\n".join(text_of(j.get(k)) for k in ("description", "requirements") if j.get(k))
        out.append(role("recruitee", slug, j["id"], j.get("title"), places, workplace, j.get("careers_url"),
                        _date(j.get("published_at") or j.get("created_at")), pay, text=tidy(text)))
    return out


def personio(slug):
    raw, host, err = None, None, None
    for tld in ("de", "com"):   # a board lives on one of the two
        try:
            raw, host = fetch(f"https://{slug}.jobs.personio.{tld}/xml?language=en"), f"{slug}.jobs.personio.{tld}"
            break
        except BoardError as e:
            err = e
    if raw is None:
        raise err
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise BoardError(f"personio: not XML for {slug}") from None
    out = []
    for p in root.iter("position"):
        def t(tag):
            return (p.findtext(tag) or "").strip()
        places = [t("office")] + [(o.text or "").strip() for o in p.iterfind("additionalOffices/office")]
        parts = [(d.findtext("name") or "").strip() + "\n" + text_of(d.findtext("value") or "")
                 for d in p.iterfind("jobDescriptions/jobDescription")]
        out.append(role("personio", slug, t("id"), t("name"), places, "", f"https://{host}/job/{t('id')}?language=en",
                        _date(t("createdAt")), text=tidy("\n\n".join(parts))))
    return out


READERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters,
           "recruitee": recruitee, "personio": personio}


# --- The list, the cache and what was seen -----------------------------------

def load_boards(path=BOARDS):
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("system") in READERS]


def _cache_path(system, slug, cache=None):
    return os.path.join(cache or CACHE, system, re.sub(r"[^A-Za-z0-9._-]", "_", slug) + ".json")


def board_roles(board, max_age_hours=20, cache=None):
    """The roles on one board: from the cache when it is fresh, else read once and kept."""
    path = _cache_path(board["system"], board["slug"], cache)
    try:
        if time.time() - os.path.getmtime(path) < max_age_hours * 3600:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    roles = READERS[board["system"]](board["slug"])
    for r in roles:
        r["company"] = board["company"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(roles, f, ensure_ascii=False)
    return roles


def load_seen(path=SEEN):
    try:
        with open(path, encoding="utf-8") as f:
            return {ln.strip() for ln in f if ln.strip()}
    except OSError:
        return set()


def add_seen(ids, path=SEEN):
    with open(path, "a", encoding="utf-8") as f:
        f.writelines(i + "\n" for i in ids)


def matches(r, title=None, place=None, remote=False, exclude=None):
    """Whether a role passes the filters. Each filter is a regular expression, matched without case."""
    where = " ".join(r["places"] + [r["workplace"]])
    if title and not re.search(title, r["title"], re.I):
        return False
    if exclude and re.search(exclude, r["title"], re.I):
        return False
    if place and not re.search(place, where, re.I):
        return False
    if remote and not re.search(r"remote|home ?office|anywhere|distributed", where + " " + r["title"], re.I):
        return False
    return True


def line(r):
    """One role in one line: company | title | places [workplace] | pay | posted | id"""
    places = "; ".join(r["places"][:3]) + (f" +{len(r['places']) - 3}" if len(r["places"]) > 3 else "")
    bits = [r.get("company", ""), r["title"], places + (f" [{r['workplace']}]" if r["workplace"] else "")]
    bits += [r["pay"] or "-", r["posted"] or "-", r["id"]]
    return " | ".join(bits)


def read_all(boards, max_age_hours, workers, say):
    """Read the boards, several hosts at once and each host at its polite pace. Return (roles, failures)."""
    roles, failures = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(board_roles, b, max_age_hours): b for b in boards}
        for n, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            board = futures[fut]
            try:
                roles.extend(fut.result())
            except (BoardError, KeyError, TypeError, AttributeError) as e:
                failures.append((board, str(e)[:120]))
            if n % 200 == 0:
                say(f"  {n} of {len(boards)} boards read")
    return roles, failures


# --- Finding a company's board -------------------------------------------------
# A board's address holds a slug: usually the company name in lower case, with or without hyphens, sometimes with
# its legal form. `probe` tries the likely slugs on every system. A company's own careers page usually links to its
# board or embeds it; `probe --page` reads that one page and picks out the address.

LEGAL = r"\b(gmbh|ag|se|kg|kgaa|ug|mbh|co|inc|llc|ltd|limited|plc|bv|b\.v\.|sa|sas|sarl|srl|spa|oy|ab|as|aps|nv|corp|corporation|company|group|holding|technologies|technology|labs|hq)\b"

PATTERNS = [   # (system, regular expression for the slug in a link or an embed)
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)"),
    ("greenhouse", r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)"),
    ("lever", r"jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9_.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)"),
    ("smartrecruiters", r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)"),
    ("recruitee", r"([A-Za-z0-9-]+)\.recruitee\.com"),
    ("personio", r"([A-Za-z0-9-]+)\.jobs\.personio\.(?:de|com)"),
]
NOT_SLUGS = {"embed", "api", "www", "jobs", "careers", "v1", "boards", "job_board", "static", "assets", "cdn"}


def slug_guesses(name):
    """The slugs a company's board most likely has, the likeliest first."""
    out = []
    for spelled in (name.lower(), name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")):
        base = unicodedata.normalize("NFKD", spelled).encode("ascii", "ignore").decode()
        words = re.findall(r"[a-z0-9]+", base)
        core = re.findall(r"[a-z0-9]+", re.sub(LEGAL, " ", base)) or words
        for parts in (core, words, core[:1]):
            for slug in ("".join(parts), "-".join(parts)):
                if slug and slug not in out:
                    out.append(slug)
    return out[:8]


def slugs_in_page(markup):
    """[(system, slug)] that a careers page links to or embeds."""
    found = []
    for system, pattern in PATTERNS:
        for slug in re.findall(pattern, markup, re.I):
            slug = urllib.parse.unquote(slug).strip(".")
            if slug.lower() not in NOT_SLUGS and (system, slug) not in found:
                found.append((system, slug))
    return found


def try_board(system, slug):
    """The number of roles the board answers with, or None when no such board answers."""
    try:
        return len(READERS[system](slug))
    except (BoardError, KeyError, TypeError, AttributeError, ET.ParseError):
        return None


def add_board(company, system, slug, listings, path=BOARDS):
    """Append a board to boards.csv, once. Return True when it was added."""
    boards = load_boards(path)
    if any(b["system"] == system and b["slug"].lower() == slug.lower() for b in boards):
        return False
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([company, system, slug, listings, dt.date.today().isoformat()])
    return True


def cmd_probe(a):
    """Find the board of a company the list does not hold yet, by its name or its careers page."""
    if a.page:
        try:
            pairs = slugs_in_page(fetch(a.page).decode("utf-8", "replace"))
        except BoardError as e:
            print(f"The page did not open: {e}. A page behind a login or a bot check is not for reading.", file=sys.stderr)
            return 1
        if not pairs:
            print("The page names no board on the six systems. The company may use another system, or load its "
                  "board by script. Try the name instead.", file=sys.stderr)
    else:
        pairs = [(system, slug) for slug in slug_guesses(a.name) for system in (a.system and [a.system] or SYSTEMS)]
    company = a.name or a.page
    hits = []
    for system, slug in pairs:
        n = try_board(system, slug)
        if n:   # an empty answer is no proof: some systems answer an unknown name with an empty board
            hits.append((system, slug, n))
            print(f"found: {system}/{slug}, {n} roles")
            if not a.all:
                break
    if not hits:
        print(f"No board found for {company}. Tried: " + ", ".join(f"{s}/{g}" for s, g in pairs[:12]), file=sys.stderr)
        return 1
    if a.add:
        for system, slug, n in hits:
            print(("added to boards.csv: " if add_board(a.name or slug, system, slug, n, a.boards)
                   else "already in boards.csv: ") + f"{system}/{slug}")
    return 0


# --- Commands ----------------------------------------------------------------

def cmd_find(a):
    boards = [b for b in load_boards(a.boards) if (not a.system or b["system"] == a.system)
              and (not a.company or re.search(a.company, b["company"] + " " + b["slug"], re.I))]
    say = (lambda s: print(s, file=sys.stderr)) if not a.quiet else (lambda s: None)
    say(f"Reading {len(boards)} boards. A board read in the last {a.max_age} hours comes from the cache.")
    roles, failures = read_all(boards, a.max_age, a.workers, say)
    found = [r for r in roles if matches(r, a.title, a.place, a.remote, a.exclude)]
    seen = load_seen(a.seen) if a.new else set()
    fresh = [r for r in found if r["id"] not in seen]
    fresh.sort(key=lambda r: (r["posted"] or ""), reverse=True)
    shown = fresh[:a.limit] if a.limit else fresh
    if a.format == "json":
        print(json.dumps([{k: v for k, v in r.items() if k not in ("text", "detail")} for r in shown],
                         ensure_ascii=False, indent=1))
    elif a.format == "csv":
        w = csv.writer(sys.stdout)
        w.writerow(["company", "title", "places", "workplace", "pay", "posted", "url", "id"])
        for r in shown:
            w.writerow([r.get("company", ""), r["title"], "; ".join(r["places"]), r["workplace"], r["pay"],
                        r["posted"], r["url"], r["id"]])
    else:
        for r in shown:
            print(line(r))
    if a.new:
        add_seen([r["id"] for r in fresh], a.seen)
    say(f"{len(roles)} roles read, {len(found)} match, {len(fresh)} {'new' if a.new else 'shown'}"
        f"{f', first {len(shown)} printed' if len(shown) < len(fresh) else ''}. Boards that failed: {len(failures)}.")
    return 0


def cmd_show(a):
    system, slug, _ = (a.id.split("/", 2) + ["", ""])[:3]
    board = {"system": system, "slug": slug, "company": slug}
    for b in load_boards(a.boards):
        if b["system"] == system and b["slug"] == slug:
            board = b
    if system not in READERS:
        print(f"Not an id from `find`: {a.id}", file=sys.stderr)
        return 2
    for r in board_roles(board, a.max_age):
        if r["id"] == a.id:
            text = r["text"] or (_smartrecruiters_text(r) if r.get("detail") else "")
            print(f"{r.get('company', '')}: {r['title']}\n{'; '.join(r['places'])} {r['workplace']}\n"
                  f"Pay: {r['pay'] or 'not stated'}. Posted: {r['posted'] or 'not stated'}.\n{r['url']}\n")
            print(text[:a.chars] + ("\n[cut: run with --chars 0 for the whole text]" if a.chars and len(text) > a.chars else "")
                  if a.chars else text)
            return 0
    print(f"No role {a.id} on that board now. It may have closed.", file=sys.stderr)
    return 1


def cmd_smoke(a):
    """Read one small board of each system once, live, and check that roles come back in the usual shape. The tests
    run on canned answers and cannot see a system change its feed; this can. Run it by hand before a release. A
    small board keeps it to a few requests: the smallest with at least ten roles."""
    chosen = {}
    for b in load_boards(a.boards):
        try:
            n = int(b.get("listings") or 0)
        except ValueError:
            continue
        if n >= 10 and n < int(chosen.get(b["system"], {}).get("listings") or 10 ** 9):
            chosen[b["system"]] = dict(b, listings=n)
    failed = 0
    for system in SYSTEMS:
        b = chosen.get(system)
        if not b:
            print(f"none    {system}: no board of this system in the list")
            continue
        try:
            roles = READERS[system](b["slug"])
            whole = [r for r in roles if r["id"] and r["title"] and r["url"]]
            if not whole:
                raise BoardError("no role came back with an id, a title and an address")
            print(f"ok      {system}/{b['slug']}: {len(roles)} roles, {len(whole)} whole")
        except Exception as e:   # any error: name the board and go on to the next system
            failed += 1
            kind = "" if isinstance(e, BoardError) else type(e).__name__ + ": "
            print(f"FAILED  {system}/{b['slug']}: {kind}{str(e)[:120]}")
    return 1 if failed else 0


def cmd_refresh(a):
    """Read every board once more and write today's counts to boards.csv. A board that fails keeps its row."""
    boards = load_boards(a.boards)
    today = dt.date.today().isoformat()
    print(f"Reading {len(boards)} boards. This takes a while: each host is asked at a polite pace.", file=sys.stderr)
    counts, failed = {}, 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures = {pool.submit(board_roles, b, 0): b for b in boards}
        for fut in concurrent.futures.as_completed(futures):
            b = futures[fut]
            try:
                counts[(b["system"], b["slug"])] = len(fut.result())
            except (BoardError, KeyError, TypeError, AttributeError):
                failed += 1
    rows = []
    for b in boards:
        n = counts.get((b["system"], b["slug"]))
        if n is not None:
            b = dict(b, listings=n, checked=today)
        if a.prune and not n:
            continue
        rows.append(b)
    with open(a.boards, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company", "system", "slug", "listings", "checked"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(counts)} boards answered, {failed} failed. {len(rows)} rows written to {a.boards}.", file=sys.stderr)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Read public company job boards and print the roles that match.")
    p.add_argument("--boards", default=BOARDS, help="the list of boards (default: boards.csv beside this file)")
    sub = p.add_subparsers(dest="command", required=True)
    f = sub.add_parser("find", help="print one line for each role that passes the filters")
    f.add_argument("--title", help="regular expression for the title, e.g. 'solutions engineer|forward deployed'")
    f.add_argument("--exclude", help="regular expression a title must not match, e.g. 'intern|junior|director'")
    f.add_argument("--place", help="regular expression for the places, e.g. 'germany|berlin|remote'")
    f.add_argument("--remote", action="store_true", help="only roles that say remote")
    f.add_argument("--company", help="regular expression for the company name or slug")
    f.add_argument("--system", choices=SYSTEMS, help="only boards on one system")
    f.add_argument("--new", action="store_true", help="only roles not printed by an earlier --new run (kept in seen.txt)")
    f.add_argument("--seen", default=SEEN, help=argparse.SUPPRESS)
    f.add_argument("--limit", type=int, default=0, help="print at most this many, newest first")
    f.add_argument("--format", choices=("line", "csv", "json"), default="line")
    f.add_argument("--max-age", type=float, default=20, help="hours a board's cached read stays fresh (default 20)")
    f.add_argument("--workers", type=int, default=6, help="boards read at once; each host keeps its own pace")
    f.add_argument("--quiet", action="store_true", help="print only the roles")
    f.set_defaults(fn=cmd_find)
    s = sub.add_parser("show", help="print one role in full, by the id that `find` printed")
    s.add_argument("id")
    s.add_argument("--chars", type=int, default=6000, help="cut the text after this many characters; 0 for all")
    s.add_argument("--max-age", type=float, default=20)
    s.set_defaults(fn=cmd_show)
    b = sub.add_parser("probe", help="find a company's board by its name, or by its careers page")
    b.add_argument("name", nargs="?", default="", help="the company's name, e.g. 'Acme Robotics GmbH'")
    b.add_argument("--page", help="the company's careers page; its links name the board")
    b.add_argument("--system", choices=SYSTEMS, help="try only this system")
    b.add_argument("--all", action="store_true", help="keep trying after the first board found")
    b.add_argument("--add", action="store_true", help="append each board found to boards.csv")
    b.set_defaults(fn=cmd_probe)
    k = sub.add_parser("smoke", help="read one small board of each system live, to catch a feed that changed")
    k.set_defaults(fn=cmd_smoke)
    r = sub.add_parser("refresh", help="read every board and write today's counts to boards.csv")
    r.add_argument("--prune", action="store_true", help="drop the boards that failed or had no roles")
    r.add_argument("--workers", type=int, default=6)
    r.set_defaults(fn=cmd_refresh)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
