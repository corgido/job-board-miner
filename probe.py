"""Find the board of a company the list does not hold yet: by its name, or by its careers page."""
import csv
import datetime as dt
import re
import sys
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET

from boards import BOARDS, FIELDS, SYSTEMS, load_boards
from readers import READERS, common
from readers.common import BoardError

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
    boards = load_boards(path, everything=True)
    if any(b["system"] == system and b["slug"].lower() == slug.lower() for b in boards):
        return False
    with open(path, newline="", encoding="utf-8") as f:
        header = next(csv.reader(f), None) or FIELDS
    row = {"company": company, "system": system, "slug": slug, "listings": listings,
           "checked": dt.date.today().isoformat(), "status": "ok", "fails": 0}
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=header, extrasaction="ignore", restval="").writerow(row)
    return True


def cmd_probe(a):
    """Find the board of a company the list does not hold yet, by its name or its careers page."""
    if a.page:
        try:
            pairs = slugs_in_page(common.fetch(a.page).decode("utf-8", "replace"))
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
