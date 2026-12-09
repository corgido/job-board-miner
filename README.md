# Public job boards

A list of about 9,700 company job boards that anyone can read, and a small program that reads them. It checks every company on the list at once and shows you the roles that match your search. Finding the jobs shouldn't be hard work.

Many companies post their roles on one of six systems: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee or Personio. Each of these offers a public feed with no login, so a program can read it. The list says which company uses which system.

![boards](https://github.com/corgido/job-board-miner/actions/workflows/boards.yml/badge.svg) ![smoke](https://github.com/corgido/job-board-miner/actions/workflows/smoke.yml/badge.svg)

Every Monday the `boards.yml` workflow reads every board on the list, live, and commits what each one did to `boards.csv`. Each row then says:

- `listings` and `checked`: how many roles the board had, and the day it last answered.
- `status`: `ok` (it answered with roles), `empty` (it answered with none), `failed` (it did not answer this week and will be asked again) or `unreachable` (it has not answered for four weeks in a row).
- `fails`: how many weeks in a row it has not answered.

No board is taken off the list for failing. An `unreachable` board is still asked every week and comes back if it answers. `find` skips it, so you don't spend requests on it. To list the boards that need someone to look into them (has the company closed, or moved its jobs?), run `grep ",unreachable," boards.csv`. Each run's report is on its page in the Actions tab.

The `boards` badge goes red only when a whole system looks broken (fewer than 80% of its good boards answered) or a host refused us. Then that system's rows are left as they were, so one bad week can't mark thousands of boards as failed. With 9,700 boards, a few always fail in any week. Those go in the report, not the badge.

The `smoke` badge runs on every push and Daily at 06:17 UTC: the unit tests, a check that every row of `boards.csv` is well formed, and one small board of each system read live.

Is this the most elegant approach? No. 
Does it work. Yes.

The simplest way to get started is to download this repo as a zip file and hand it over to the AI you are already using. You will need a subscription that includes a code execution environment and enable/allow network egress. If you do not know what this, your AI ought to be able to help guide you.

This can be a starting point for your own job hunt agent where the bulk of the work is done by the machine without using tokens.


## Use it

You need Python 3.9 or later. Nothing else to install.

```
python3 boards.py find --title "solutions engineer|customer success" --place "germany|remote"
```

The first run reads every board, which takes a while. Later runs that day come from the saved copy.

- `--new` shows only roles you have not seen before. Use it for a daily check.
- `--exclude "intern|director"` leaves out titles you never want.
- `--limit 30` shows the newest 30.
- `show <id>` prints one role in full, by the id at the end of its line.
- `probe "Company Name"` finds the board of a company that is not on the list. `--add` adds it.
- `probe --page <careers page>` finds it from the company's careers page instead.
- `refresh` reads every board again and writes each one's count and status to the list. The weekly workflow does this for you. `--report report.md` writes a summary, `--light` skips the long texts where it can, and `--prune` drops the boards that did not answer.
- `smoke` reads one small board of each system, live, and says whether each still answers in the usual shape. Run it before you rely on a new copy.

## With an AI agent

Give the folder to your agent and tell it to read `AGENTS.md`. That file says how to help you while spending few of your tokens. It also covers what we learned from a month of reading these boards.

## Privacy and manners

The program sends its own name and the board's address. It sends nothing about you. Your search runs on your machine.

It reads politely: it pauses between requests to one host, waits when a host asks, and stops after two refusals. Please keep it that way. If the boards get hammered, they close their feeds to everyone.

Give your copy its own name, so that a block on one copy does not reach every copy. Set `BOARDS_READER_NAME` before you run it, for example `export BOARDS_READER_NAME="my-job-reader/1.0"`. A name for the program, never your own name.

It never applies for you, never contacts anyone, and never reads LinkedIn or any site behind a login.

## Licence

PolyForm Noncommercial 1.0.0. See `LICENSE.md`.
