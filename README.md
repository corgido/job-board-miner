# Job Board Miner

![boards](https://github.com/corgido/job-board-miner/actions/workflows/boards.yml/badge.svg) ![smoke](https://github.com/corgido/job-board-miner/actions/workflows/smoke.yml/badge.svg)

**About 9,700 company job boards, a small Python reader, and a list that keeps itself up to date.**

Many companies post their roles on one of six hiring systems: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee or Personio. Each one has a public feed that needs no login. This repo lists which company uses which system, and gives you a program that reads them all and shows you the roles that match your search.

It's a head start for building your own job-hunting agent, not a finished product. Free for personal, non-commercial use ([licence](#licence)).

<!-- boards:start -->
**9,638 of 9,692 job boards working** at the weekly check on 2026-12-14: 9,458 with open roles, 180 with none. 54 did not answer this week and will be asked again; 0 have not answered for 4 weeks.

| System | Boards | Working | With roles | Not answering |
|---|--:|--:|--:|--:|
| greenhouse | 4,189 | 4,152 | 4,074 | 37 |
| lever | 257 | 257 | 248 | 0 |
| ashby | 1,503 | 1,497 | 1,485 | 6 |
| smartrecruiters | 749 | 749 | 741 | 0 |
| recruitee | 974 | 970 | 949 | 4 |
| personio | 2,020 | 2,013 | 1,961 | 7 |
<!-- boards:end -->

*The numbers above are rewritten every Monday by the weekly check. Nobody edits them by hand.*

## Who it's for

- **Job seekers** who want roles straight from the company's own board, where they appear first and stay longest.
- **Agent tinkerers** who want to learn how AI agents work by building one that does something useful. If you have a quiet week coming up, this is a good place to start.

## Try it

You need Python 3.9 or later. Nothing else to install.

```
python3 boards.py find --title "customer success|solutions" --place "germany|remote" --limit 30
```

Each match comes back as one line: company, title, places, pay (if stated), date posted and an id.

```
n8n | Strategic Customer Success Manager (DACH) - Remote | Germany; Norway; Estonia +17 [remote] | - | 2026-12-04 | ashby/n8n/40093b9a-…
n8n | Head of Support Engineering (Remote Europe) | Germany; Netherlands; Portugal +9 [remote] | - | 2026-12-09 | ashby/n8n/c0d382eb-…
```

Then `python3 boards.py show <id>` prints one role in full.

The first run reads every board, which takes a while. Later runs that day come from a saved copy. Add `--new` from then on to see only roles you haven't seen before.

## Browse in your browser

Open `viewer.html` in your browser. There's nothing to install.

- **Get the latest list.** This downloads `boards.csv` from GitHub: every board on the list, and how each one answered at the last weekly check. It doesn't download any jobs.
- **Find a company.** See whether it's on the list, which hiring system it uses, and open its job board.
- **See how the list is doing.** The same figures as above, and the boards that did not answer.
- **Browse roles from your search.** After you, or your AI, have run `find`, choose your job-board-miner folder. The page reads the roles saved in the `cache` folder and lets you filter them. It doesn't contact any job board.

The page connects to the internet only when you get the list or open a link. If you fork this repo, change `GITHUB_OWNER` and `GITHUB_REPO` at the top of the script in `viewer.html`, so the page reads your copy of the list.

## Build your own job agent

The idea is a split of work. **Code does the collecting and filtering. Your AI does the judging.**

The program reads every board and keeps the roles on your machine. That costs no AI tokens at all. Your agent then runs `find` with your search and reads only the few dozen lines that match, instead of thousands of listings. Judging a role is where the tokens go, so the less your AI has to read, the less you spend.

1. **Download the repo** (or the zip) and give the folder to the AI you already use. It needs to be able to run code and reach the internet. If you're not sure whether yours can, ask it.
2. **Tell it to read [`AGENTS.md`](AGENTS.md).** That file tells your agent how to help you while spending few of your tokens. It also has what we learned from a month of reading these boards: what "hybrid" usually means, how to tell requirements from wishes, and so on.
3. **After a few rounds,** ask your agent to help you write a short profile and some simple rules, and let code filter the roles by them first. Your AI reads fewer roles, and you spend less.
4. **Save your search as a small script.** Then you can run it yourself every morning, even on a day with no AI usage left: one command, and only the new roles that match.

A cloud workspace may forget everything between sessions, including which roles you've already seen, and it may need the boards' hosts allowed. For a daily check, run it on your own machine.

## How it stays up to date

Nobody maintains this list by hand. Two GitHub Actions workflows do it.

- **Every Monday** (`boards.yml`) reads every board on the list, live, and commits what each one did to `boards.csv`. It also rewrites the numbers at the top of this file. Each run's report is on its page in the Actions tab.
- **Every other day** (`smoke.yml`, 06:17 UTC, and on every code push) runs the unit tests, checks that every row of `boards.csv` is well formed, and reads one small board of each system, live. If a platform changes the shape of its feed, this catches it within a day.

A few safeguards keep one bad week from doing damage:

- **No board is ever removed for failing.** A board that doesn't answer is marked and asked again next week. After four silent weeks it's marked `unreachable`. `find` skips it, but the weekly check still asks, and it comes back if it answers.
- **A broken platform doesn't wipe the list.** If fewer than 80% of a system's good boards answer, or a host refuses us, that system's rows are left as they were and the `boards` badge goes red. A few single boards always fail at this size. Those go in the report, not the badge.

Each row of `boards.csv` says:

| Column | Meaning |
|---|---|
| `listings` | How many roles the board had at the last check |
| `checked` | The day it last answered |
| `status` | `ok` (answered with roles), `empty` (answered with none), `failed` (didn't answer this week) or `unreachable` (no answer for four weeks in a row) |
| `fails` | How many weeks in a row it hasn't answered |

To list the boards that need a person to look into them (has the company closed, or moved its jobs?), run `grep ",unreachable," boards.csv`.

## How the list was built

Is it the most elegant approach? No. Does it work? Yes.

There's no master list of which company uses which hiring system, so this one was built by brute force:

1. Swarms of AI agents guessed company names and the board names (slugs) they were likely to use.
2. A public web crawl index ([Common Crawl](https://commoncrawl.org/)) widened the net with slugs that real pages linked to.
3. Every guess was tried once against each system's public feed. The boards that answered went on the list.

That's how it reached about 9,700 boards without anyone typing them in. You can grow it the same way, one company at a time, with `probe`.

**What it doesn't cover:** companies that use other systems, such as Workday, Join, Softgarden, d.vinci or their own careers site. The reader can't read those yet.

## Commands

| Command | What it does |
|---|---|
| `find` | Prints one line for each role that passes your filters. `--title`, `--place`, `--exclude "intern\|director"`, `--remote`, `--company`, `--system`, `--limit 30`, `--new` (only roles you haven't seen), `--format csv\|json` |
| `show <id>` | Prints one role in full, by the id at the end of its line |
| `probe "Company Name"` | Finds the board of a company that isn't on the list. `--add` adds it. `probe --page <careers page>` finds it from the company's careers page instead |
| `smoke` | Reads one small board of each system, live, and says whether each still answers in the usual shape. Run it before you rely on a new copy |
| `refresh` | Reads every board again and writes each one's count and status to the list. The weekly workflow does this for you. `--report report.md` writes a summary, `--light` skips the long texts where it can, `--prune` drops the boards that didn't answer from your copy |
| `stats` | Prints how many boards work. `--readme README.md` rewrites the count at the top of this file |

`python3 boards.py <command> --help` gives the full options.

## Privacy and manners

The program sends its own name and the board's address. It sends nothing about you. Your search runs on your machine.

It reads politely: it pauses between requests to one host, waits when a host asks, and stops after two refusals. Please keep it that way. If the boards get hammered, they close their feeds to everyone.

Give your copy its own name, so that a block on one copy doesn't reach every copy. Set `BOARDS_READER_NAME` before you run it, for example `export BOARDS_READER_NAME="my-job-reader/1.0"`. Use a name for the program, never your own name.

It never applies for you, never contacts anyone, and never reads LinkedIn or any site behind a login.

## Ideas for what to build

Fork it and take it somewhere else. A few directions:

- A morning digest: run your saved search on a schedule and send yourself the new matches.
- A scorer: have a small, cheap model rate each new role against your profile before you read it.
- A reader for a seventh system, if its feed is public and needs no login. Write one reader function in `boards.py` that returns the same shape as the others and add it to `READERS`.
- Research on the `unreachable` boards: where did those companies move their jobs?

If you build something with it, I'd love to hear about it. Open an issue and tell me.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md). That makes it **source-available, not open source** in the strict sense.

In short: you're free to use, change and share it for your own job search, for learning, for research, or for a non-profit. It's not for selling, or for use in commercial products.
