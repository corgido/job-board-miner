"""Check the boards and the readers: `refresh` (the weekly check of every board, and its report), `smoke` (one
small board of each system, live) and `stats` (the count in the README, between its markers)."""
import concurrent.futures
import datetime as dt
import re
import sys
import time

from boards import SYSTEMS, UNREACHABLE_AFTER, board_roles, load_boards, write_boards
from readers import READERS, greenhouse, personio
from readers.common import BoardError, Skipped

HEALTHY = 0.8   # share of a system's good boards that must answer; below it the system is to blame, not the boards


def cmd_smoke(a):
    """Read one small board of each system once, live, and check that roles come back in the usual shape. The tests
    run on canned answers and cannot see a system change its feed; this can. Run it by hand before a release. A
    small board keeps it to a few requests: the smallest with at least ten roles."""
    chosen = {}
    for b in load_boards(a.boards):
        if b.get("status") not in (None, "", "ok"):   # only a board that answered with roles last time
            continue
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


def check_board(board, light=False):
    """Read one board live. Return (outcome, roles, error). The outcome is ok, empty, failed (no answer), broken (an
    answer the reader could not read: a feed that changed shape) or skipped (not asked, the host refused us).
    Light leaves out the long texts where a system allows it, and keeps no cache: a check needs the shape, not the text."""
    try:
        if not light:
            roles = board_roles(board, 0)
        elif board["system"] == "greenhouse":
            roles = greenhouse.read(board["slug"], content=False)
        elif board["system"] == "personio":
            roles = personio.read(board["slug"], texts=False)
        else:
            roles = READERS[board["system"]](board["slug"])
    except Skipped as e:
        return "skipped", None, str(e)
    except BoardError as e:
        return "failed", None, str(e)
    except Exception as e:   # any other error is the reader's: the feed answered in a shape it does not know
        return "broken", None, f"{type(e).__name__}: {e}"
    if not roles:
        return "empty", roles, ""
    if not any(r["id"] and r["title"] and r["url"] for r in roles):
        return "broken", roles, "no role came back with an id, a title and an address"
    return "ok", roles, ""


def _health(boards, results):
    """For each system: (good boards asked, of those the ones that answered). A good board answered last time."""
    out = {}
    for b in boards:
        outcome = results[(b["system"], b["slug"])][0]
        if b.get("status") in ("failed", "unreachable") or outcome == "skipped":
            continue
        asked, answered = out.get(b["system"], (0, 0))
        out[b["system"]] = (asked + 1, answered + (outcome in ("ok", "empty")))
    return out


def cmd_refresh(a):
    """Read every board once more, live, and write what each one did to boards.csv: its count and the day it last
    answered, its status and the checks in a row it failed. No board is dropped for failing unless --prune is given.
    When most of one system's good boards fail at once, the system changed or refused us; then its boards keep their
    rows as they were, and the run ends with an error so that a person looks."""
    boards = load_boards(a.boards, everything=True)
    today = dt.date.today().isoformat()
    started = time.monotonic()
    print(f"Reading {len(boards)} boards. This takes a while: each host is asked at a polite pace.", file=sys.stderr)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures = {pool.submit(check_board, b, a.light): b for b in boards}
        for n, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            b = futures[fut]
            outcome, roles, error = fut.result()
            results[(b["system"], b["slug"])] = (outcome, len(roles) if roles is not None else None, error)
            if n % 500 == 0:
                print(f"  {n} of {len(boards)} boards read", file=sys.stderr)

    health = _health(boards, results)
    sick = {s for s, (asked, answered) in health.items() if asked >= 20 and answered < HEALTHY * asked}
    rows, changes = [], {"unreachable": [], "back": [], "broken": [], "failed": [], "skipped": []}
    for b in boards:
        outcome, n, error = results[(b["system"], b["slug"])]
        was = b.get("status") or ""
        row = dict(b, status=was, fails=int(b.get("fails") or 0))
        if outcome in ("ok", "empty"):
            row.update(listings=n, checked=today, status=outcome, fails=0)
            if was in ("failed", "unreachable"):
                changes["back"].append((b, ""))
        elif outcome == "skipped" or b["system"] in sick:
            if outcome == "skipped":
                changes["skipped"].append((b, error))
        else:
            row["fails"] += 1
            row["status"] = "unreachable" if row["fails"] >= UNREACHABLE_AFTER else "failed"
            changes["broken" if outcome == "broken" else "failed"].append((b, error))
            if row["status"] == "unreachable" and was != "unreachable":
                changes["unreachable"].append((b, error))
        if a.prune and b["system"] not in sick and outcome in ("empty", "failed", "broken"):
            continue
        rows.append(row)
    write_boards(rows, a.boards)

    minutes = (time.monotonic() - started) / 60
    report = _report(today, minutes, boards, rows, results, health, sick, changes)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(report)
    print(report.splitlines()[1], file=sys.stderr)
    for s in sorted(sick):
        print(f"UNHEALTHY  {s}: only {health[s][1]} of {health[s][0]} good boards answered. Its rows were left as "
              "they were. The feed may have changed, or the host refused us.", file=sys.stderr)
    if changes["skipped"]:
        print(f"REFUSED    {len(changes['skipped'])} boards not asked: a host refused twice.", file=sys.stderr)
    return 1 if sick or changes["skipped"] else 0


def _report(today, minutes, boards, rows, results, health, sick, changes, cap=200):
    """The check in Markdown: one table by system, then the boards that changed or failed."""
    tally = {}
    for b in boards:
        outcome = results[(b["system"], b["slug"])][0]
        t = tally.setdefault(b["system"], {})
        t[outcome] = t.get(outcome, 0) + 1
    unreachable = {}
    for r in rows:
        if r["status"] == "unreachable":
            unreachable[r["system"]] = unreachable.get(r["system"], 0) + 1
    count = lambda k: sum(t.get(k, 0) for t in tally.values())   # noqa: E731
    out = [f"# Board check, {today}",
           f"{len(boards)} boards read in {minutes:.0f} minutes. {count('ok') + count('empty')} answered "
           f"({count('ok')} with roles, {count('empty')} empty), {count('failed')} did not answer, "
           f"{count('broken')} answered in a shape the reader could not read, {count('skipped')} were not asked.",
           "| System | Boards | With roles | Empty | No answer | Unreadable | Not asked | Unreachable | Good boards that answered |",
           "|---|--:|--:|--:|--:|--:|--:|--:|--:|"]
    for s in SYSTEMS:
        t = tally.get(s)
        if not t:
            continue
        asked, answered = health.get(s, (0, 0))
        share = f"{answered}/{asked} ({answered / asked:.0%})" if asked else "-"
        out.append(f"| {s}{' **unhealthy**' if s in sick else ''} | {sum(t.values())} | {t.get('ok', 0)} | "
                   f"{t.get('empty', 0)} | {t.get('failed', 0)} | {t.get('broken', 0)} | {t.get('skipped', 0)} | "
                   f"{unreachable.get(s, 0)} | {share} |")
    out.append("")
    if sick:
        out.append("**Unhealthy:** " + ", ".join(sorted(sick)) + f". Fewer than {HEALTHY:.0%} of the good boards "
                   "answered, so the feed changed or the host refused us. These boards keep their rows as they were.\n")
    if changes["skipped"]:
        out.append(f"**Refused:** a host refused twice, and {len(changes['skipped'])} boards were not asked. "
                   "Their rows are as they were.\n")
    titles = {"unreachable": f"Now unreachable (no answer {UNREACHABLE_AFTER} checks in a row: look by hand)",
              "back": "Answering again", "broken": "Unreadable answers (a reader may need a fix)",
              "failed": "No answer this week (asked again next week)"}
    for key, title in titles.items():
        items = changes[key]
        if not items:
            continue
        out.append(f"## {title}: {len(items)}\n")
        for b, error in items[:cap]:
            out.append(f"- {b['company']}: `{b['system']}/{b['slug']}`" + (f" ({error[:120]})" if error else ""))
        if len(items) > cap:
            out.append(f"- and {len(items) - cap} more. Every board's status is in boards.csv.")
        out.append("")
    return "\n".join(out)


README_START, README_END = "<!-- boards:start -->", "<!-- boards:end -->"


def stats_block(rows):
    """How many boards answered at the last check, in Markdown, from the statuses in boards.csv."""
    tally = {}
    for r in rows:
        tally.setdefault(r["system"], {}).setdefault(r.get("status") or "", 0)
        tally[r["system"]][r.get("status") or ""] += 1
    count = lambda k: sum(t.get(k, 0) for t in tally.values())   # noqa: E731
    dates = [r["checked"] for r in rows if re.fullmatch(r"\d{4}-\d{2}-\d{2}", r.get("checked") or "")]
    when = f" on {max(dates)}" if dates else ""
    answered = count("ok") + count("empty")
    out = [f"**{answered:,} of {len(rows):,} job boards working** at the weekly check{when}: {count('ok'):,} with open "
           f"roles, {count('empty'):,} with none. {count('failed'):,} did not answer this week and will be asked again; "
           f"{count('unreachable'):,} have not answered for {UNREACHABLE_AFTER} weeks."
           + (f" {count(''):,} are not checked yet." if count("") else ""),
           "", "| System | Boards | Working | With roles | Not answering |", "|---|--:|--:|--:|--:|"]
    for s in SYSTEMS:
        t = tally.get(s)
        if t:
            out.append(f"| {s} | {sum(t.values()):,} | {t.get('ok', 0) + t.get('empty', 0):,} | {t.get('ok', 0):,} | "
                       f"{t.get('failed', 0) + t.get('unreachable', 0):,} |")
    return "\n".join(out)


def cmd_stats(a):
    """Print how many boards work, from boards.csv. With --readme, write it between the markers in that file."""
    block = stats_block(load_boards(a.boards, everything=True))
    print(block)
    if not a.readme:
        return 0
    with open(a.readme, encoding="utf-8") as f:
        text = f.read()
    start, end = text.find(README_START), text.find(README_END)
    if start < 0 or end < start:
        print(f"{a.readme} has no {README_START} ... {README_END} markers: add them where the count should go.",
              file=sys.stderr)
        return 1
    new = text[:start + len(README_START)] + "\n" + block + "\n" + text[end:]
    if new != text:
        with open(a.readme, "w", encoding="utf-8") as f:
            f.write(new)
    return 0
