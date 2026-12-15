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

This file holds the command line, `find` and `show`, the cache and the filters. The rest sits beside it:
readers/ has one file for each system, check.py the weekly check, smoke and stats, and probe.py finds new boards.
"""
import argparse
import concurrent.futures
import csv
import json
import os
import re
import sys
import time

PARTS = ("readers", "check", "probe")   # the files beside this one; it does not run without them


def _missing(e):
    """A plain message when one of PARTS was not copied along with this file: a common slip with a download."""
    if e.name in PARTS or (e.name or "").startswith("readers."):
        sys.exit(f"{e.name.split('.')[0]} is missing. boards.py needs the files beside it: the readers/ folder, "
                 "check.py and probe.py. Download the whole project, not boards.py alone.")
    raise e


try:
    from readers import READERS, smartrecruiters
    from readers.common import BoardError
except ModuleNotFoundError as e:
    _missing(e)

HERE = os.path.dirname(os.path.abspath(__file__))
BOARDS = os.path.join(HERE, "boards.csv")
CACHE = os.path.join(HERE, "cache")   # each board's last read; delete any of it by hand whenever you like
SEEN = os.path.join(HERE, "seen.txt")
SYSTEMS = ("greenhouse", "lever", "ashby", "smartrecruiters", "recruitee", "personio")

# The columns of boards.csv. `checked` is the day the board last answered. `status` is what the last check found:
# ok (roles), empty (answered with none), failed (no answer, will be asked again) or unreachable (no answer for
# UNREACHABLE_AFTER checks in a row: the company may be gone or have moved its jobs, so it needs a person to look).
# `fails` counts the checks in a row with no answer. A board is never dropped for failing; `find` skips unreachable ones.
FIELDS = ["company", "system", "slug", "listings", "checked", "status", "fails"]
STATUSES = ("ok", "empty", "failed", "unreachable")
UNREACHABLE_AFTER = 4


# --- The list, the cache and what was seen -----------------------------------

def load_boards(path=BOARDS, everything=False):
    """The boards in the list. Unreachable ones are left out unless everything is asked for."""
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("system") in READERS
                and (everything or r.get("status") != "unreachable")]


def write_boards(rows, path=BOARDS):
    """Write the whole list at once, so a run that stops halfway leaves the old list whole."""
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def _cache_path(system, slug, cache=None):
    return os.path.join(cache or CACHE, system, re.sub(r"[^A-Za-z0-9._-]", "_", slug) + ".json")


def board_roles(board, max_age_hours=20, cache=None):
    """The roles on one board: from the cache when it is fresh, else read once and kept."""
    move_old_cache(cache or CACHE)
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



def move_old_cache(new):
    old = os.path.join(os.path.dirname(new), ".cache")
    if os.path.isdir(old) and not os.path.exists(new):
        try:
            os.rename(old, new)
        except OSError:
            pass   # nothing lost: the boards are read again when needed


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
            text = r["text"] or (smartrecruiters.full_text(r) if r.get("detail") else "")
            print(f"{r.get('company', '')}: {r['title']}\n{'; '.join(r['places'])} {r['workplace']}\n"
                  f"Pay: {r['pay'] or 'not stated'}. Posted: {r['posted'] or 'not stated'}.\n{r['url']}\n")
            print(text[:a.chars] + ("\n[cut: run with --chars 0 for the whole text]" if a.chars and len(text) > a.chars else "")
                  if a.chars else text)
            return 0
    print(f"No role {a.id} on that board now. It may have closed.", file=sys.stderr)
    return 1


def main(argv=None):
    try:
        import check, probe   # they import from this file, so they are imported once it has loaded
    except ModuleNotFoundError as e:
        _missing(e)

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
    b.set_defaults(fn=probe.cmd_probe)
    k = sub.add_parser("smoke", help="read one small board of each system live, to catch a feed that changed")
    k.set_defaults(fn=check.cmd_smoke)
    r = sub.add_parser("refresh", help="read every board and write each one's count and status to boards.csv")
    r.add_argument("--prune", action="store_true", help="drop the boards that failed or had no roles")
    r.add_argument("--workers", type=int, default=6, help="boards read at once; each host keeps its own pace")
    r.add_argument("--light", action="store_true", help="leave out the long texts where a system allows, keep no cache")
    r.add_argument("--report", help="write a Markdown report of the check to this file")
    r.set_defaults(fn=check.cmd_refresh)
    t = sub.add_parser("stats", help="print how many boards work, from the statuses in boards.csv")
    t.add_argument("--readme", help="also write the count between the boards markers in this file, e.g. README.md")
    t.set_defaults(fn=check.cmd_stats)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    # Run as the module `boards`, the one that check.py and probe.py import, so that only one copy of it is loaded.
    import boards
    sys.exit(boards.main())
