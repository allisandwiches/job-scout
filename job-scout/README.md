# Job Scout

**Version 2.0** · [What's new](CHANGELOG.txt)

A personal job-search tracker that runs on your own computer. It has two parts:

- **The board** (`server.py`): a local dashboard at `http://localhost:8000` with a pipeline overview, an application funnel, a kanban board, a sortable list, scan history, and a drawer for editing each job (status, fit, interview round, notes, attached resume and cover letter).
- **The scanner** (`scan.py`): checks public job boards, scores each posting 1–10 for fit against your settings, and adds new matches to the board.

Everything is stored in a `data/` folder next to the code. No accounts, no cloud, no third-party Python packages. It works for any field: you describe the roles, places and skills you care about in `config.json`.

## Quick start

Requires Python 3.8 or newer.

```bash
git clone https://github.com/<you>/job-scout.git
cd job-scout
cp config.example.json config.json     # Windows: copy config.example.json config.json
python server.py                       # opens the board in your browser
```

In a second terminal:

```bash
python scan.py --dry-run   # see what would be added
python scan.py             # add new matches to the board
```

The board refreshes itself every few seconds, so new roles appear without reloading.

## Setting up your search (`config.json`)

| Setting | What it does |
|---|---|
| `title_include` | A posting is considered only if its title contains one of these. |
| `core_titles` | Titles that are an exact fit (4 title points instead of 2). |
| `title_exclude` | Skip titles containing any of these (e.g. `director`, `intern`). |
| `exclude_text` | Skip postings whose title or description contains any of these. |
| `senior_title_words`, `senior_years` | Senior titles, or postings asking for this many years, lose 2 points. "Lead" loses 1. |
| `years_limited_titles`, `max_years_for_limited_titles` | For these titles, skip postings that ask for this many years of experience or more. |
| `local_locations` | Your area. Scores highest and powers the board's **Local** filter. |
| `locations_include` | Other places you'd accept (`remote`, `hybrid`, other cities). Postings in any other named city are skipped. |
| `locations_exclude` | Countries or cities to always skip unless the role is remote. |
| `skill_groups` | Skill areas from your resume. Each group found in a posting adds a point (up to 4). |
| `min_score` | Only postings scoring at least this are added. |
| `max_age_days` | Ignore postings older than this. |
| `skip_urls` | Links to never add (for example, roles you already applied to elsewhere). |
| `board` | Title, subtitle and labels shown on the board. |

**Fit score** = title (0–4) + location (0–2) + skills (0–4) − seniority (0–2), capped at 1–10. Each job's drawer shows the reasoning.

Test your rules offline with `python scan.py --selftest` (uses a built-in test config).

## Job sources

| Source | Config | Notes |
|---|---|---|
| Greenhouse company boards | `greenhouse_boards` | Slug from `boards.greenhouse.io/<slug>` |
| Lever company boards | `lever_boards` | Slug from `jobs.lever.co/<slug>` |
| Ashby company boards | `ashby_boards` | Slug from `jobs.ashbyhq.com/<slug>` |
| Amazon | `amazon_queries`, `amazon_location` | Leave `amazon_location` blank to turn off |
| Public Google Sheets | `sheets` | Many communities keep job lists in a sheet; map its column names |
| RSS / Atom feeds | `rss_feeds` | Niche job boards often have one |
| Remote aggregators | `aggregators` | RemoteOK, Remotive, We Work Remotely, Himalayas, Jobicy |
| Adzuna | `adzuna` | Local full-time jobs from many sites; free API key |
| USAJOBS | `usajobs` | US federal jobs; free API key |

`company_names` turns board slugs into readable names. A source that fails is listed in the scan output and on the board's Scan history page; the rest of the scan carries on.

## Running scans on a schedule

**macOS / Linux** (`crontab -e`), twice a day:

```
20 11,17 * * * cd /path/to/job-scout && /usr/bin/python3 scan.py >> data/cron.log 2>&1
```

**Windows**: open Task Scheduler → Create Basic Task → Daily → Action "Start a program":
- Program: `python` (or the full path to `python.exe`)
- Arguments: `scan.py`
- Start in: the `job-scout` folder

Add a second trigger for an afternoon run if you like. Your computer needs to be on at those times.

## Email digest (optional)

Fill in the `email` section, set the password as an environment variable, then run `python scan.py --email`:

```bash
export JOB_SCOUT_SMTP_PASSWORD="your-app-password"     # Windows: setx JOB_SCOUT_SMTP_PASSWORD "your-app-password"
```

For Gmail, use an [App Password](https://support.google.com/accounts/answer/185833), not your normal password.

## Moving data in and out

- **Export:** the board's **Export CSV** button downloads every job.
- **Import:** `python server.py --import jobs.csv` adds jobs from a CSV in the same format (for example, an export from another copy of Job Scout). Jobs whose link is already on the board are skipped. Attached files don't come along in a CSV; re-attach them on the board.
- **Backup:** copy the `data/` folder.

## Privacy

The server only listens on `127.0.0.1`, so other devices on your network can't reach it. `config.json` and `data/` are in `.gitignore`, so your search settings, jobs, notes and attached documents stay out of git. Don't commit API keys or passwords.

## Project layout

```
server.py            local web server + CSV import
scan.py              job board scanner and fit scoring
jobscout_store.py    SQLite storage shared by both
web/index.html       the board
web/local-bridge.js  connects the board to server.py
config.example.json  starting settings (copy to config.json)
sample_job.json      the template job added on first run
data/                created on first run; your jobs and files (git-ignored)
```

## License

MIT. See [LICENSE](LICENSE).
