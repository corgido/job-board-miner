# Public job boards

A list of about 9,700 company job boards that anyone can read, and a small program that reads them. It checks every company on the list at once and shows you the roles that match your search.

Many companies post their roles on one of six systems: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee or Personio. Each of these offers a public feed with no login, so a program can read it. The list says which company uses which system.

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
- `refresh` reads every board again and updates the list. Run it once a month.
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
