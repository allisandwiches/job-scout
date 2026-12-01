# 🎯 Job Scout: Your Personal Job-Search Dashboard

**Job Scout** checks job boards for you, filters out the roles that don't fit, rates how good a match each one is, and puts the rest on a dashboard. You track every application there, from first look to offer.

**Everything stays on your computer.** No accounts, no subscriptions, nothing uploaded anywhere.

It works for **any job in any field**: project management, design, engineering, healthcare, operations, marketing, anything. You tell it what you're looking for in one settings file.

**Version 2.0** · [What's new](CHANGELOG.txt)

![The Job Scout dashboard](docs/screenshots/dashboard.png)

---

## ✨ What you get

Every match lands on your board with a score and a reason, like this:

> 🟢 **Project Coordinator, Northwind Health** (Springfield, IL) · **Fit 9/10**
> *Why it fits:* Title 4/4: core title ('project coordinator'). Location 2/2: Springfield, IL, in your area. Skills 3/4: Agile / scrum, Project tools (Jira, Asana, Smartsheet), Reporting and data.

…plus a place to track everything that happens next:

| | |
|---|---|
| 📊 **Dashboard** | Your pipeline at a glance, your application funnel (applied → heard back → interviewed → offer), and applications that are overdue for a follow-up |
| 🗂️ **Board** | Every job as a card, in columns from *New* to *Interested*, *Applied*, *Interviewing* and *Offer* |
| 📝 **Job details** | Status, interview round, dates, pay, notes, and the exact resume and cover letter you sent |
| 📋 **All jobs** | A sortable list with one-click filters like *No response* and *Reached panel*, plus Export to CSV |
| 🕒 **Scan history** | Proof your automatic scans ran, and which sources need fixing |

![Board view](docs/screenshots/board.png)

---

## 🧰 What you need

| You need | Notes |
|---|---|
| **A computer** | Windows, Mac or Linux |
| **Python 3.8 or newer** | Free at [python.org](https://www.python.org/downloads/). Nothing else to install |
| **10–15 minutes** | One-time setup |
| **Your resume** | To pick out your job titles and skills for the settings file |
| *(Optional)* **Free API keys** | Only for Adzuna (local jobs) or USAJOBS (US federal jobs) |

---

## 🏃 Setup walkthrough (5 steps)

### Step 1: Download Job Scout

At the top of this GitHub page, click the green **`<> Code`** button → **Download ZIP**, then unzip it somewhere easy to find, like your Documents folder. *(No GitHub account needed.)*

> 💡 **Tip:** If you use git, `git clone https://github.com/<your-username>/job-scout.git` works too.

### Step 2: Make your settings file

In the `job-scout` folder, make a copy of **`config.example.json`** and name the copy **`config.json`**.

### Step 3: Fill in your settings

Open `config.json` in any text editor (Notepad, TextEdit, VS Code). The main things to change:

| Setting | What to put there | Example |
|---|---|---|
| `title_include` | Job titles you want | `"project manager"`, `"data analyst"` |
| `core_titles` | Your exact-fit titles (score highest) | `"project coordinator"` |
| `title_exclude` | Titles you **don't** want | `"director"`, `"intern"` |
| `local_locations` | Your city or area | `"springfield"`, `", il"` |
| `locations_include` | Other places you'd take | `"remote"`, `"hybrid"` |
| `skill_groups` | Skills from your resume | `"Agile": ["agile", "scrum"]` |
| `greenhouse_boards` | Companies you'd love to work at | `"figma"` (from `boards.greenhouse.io/figma`) |

> 💡 **Tip:** Be specific about what you *don't* want. Excluding titles like "senior" or "director", and phrases like "security clearance required", saves you a lot of scrolling.

> 💡 **Tip:** Keep the quotes and commas exactly as they are in the example. If something breaks, compare your file with `config.example.json`.

### Step 4: Open your board

Open a terminal in the `job-scout` folder:
- **Windows:** open the folder, click the address bar, type `cmd` and press Enter
- **Mac:** right-click the folder → **New Terminal at Folder**

Then run:

```bash
python server.py
```

Your board opens in your browser at **http://localhost:8000**. Leave this window open while you use it.

> 💡 **Tip:** On a Mac you may need to type `python3` instead of `python`.

### Step 5: Find your first jobs

Open a **second** terminal in the same folder and run:

```bash
python scan.py
```

Watch the matches roll in, each with its fit score. They'll appear on your board within a few seconds.

![A scan in the terminal](docs/screenshots/scan.png)

> 💡 **Tip:** Run `python scan.py --dry-run` first to preview what it finds without adding anything.

**🎉 That's it!** Click any job to open it, move it along as you apply, and attach the resume you sent.

![Job details with attached resume](docs/screenshots/job-details.png)

---

## 🔁 Make it automatic

Have Job Scout scan on its own, for example twice a day.

**Windows:** open **Task Scheduler** → *Create Basic Task* → *Daily* → *Start a program*
- Program: `python`
- Arguments: `scan.py`
- Start in: your `job-scout` folder

**Mac / Linux:** run `crontab -e` and add this line (scans at 11:20 AM and 5:20 PM):

```
20 11,17 * * * cd /path/to/job-scout && /usr/bin/python3 scan.py >> data/cron.log 2>&1
```

> 💡 **Tip:** Scans only run while your computer is on. Check **Scan history** on the board to confirm they're working.

### 📬 Want new jobs emailed to you?

Fill in the `email` section of `config.json`, then set your email password once:

```bash
export JOB_SCOUT_SMTP_PASSWORD="your-app-password"      # Mac / Linux
setx JOB_SCOUT_SMTP_PASSWORD "your-app-password"        # Windows
```

Then add `--email` to your scan: `python scan.py --email`

> 💡 **Tip:** For Gmail, use an [App Password](https://support.google.com/accounts/answer/185833), not your normal password.

---

## 🎯 How fit scores work

Every posting is scored out of **10**:

| | Points |
|---|---|
| 🏷️ Job title matches what you want | up to 4 |
| 📍 Local or remote | up to 2 |
| 🛠️ Skills from your resume appear in the posting | up to 4 |
| 📉 Senior or lead role, or asks for more years than you set | −1 or −2 |

Roles you'd never want (excluded titles, the wrong country, required languages you don't speak) are filtered out before you ever see them.

---

## 🌐 Where it looks

| Source | How to add it |
|---|---|
| 🏢 **Company career pages** (Greenhouse, Lever, Ashby) | Add the company name from its careers link |
| 🌍 **Remote job sites** (RemoteOK, Remotive, We Work Remotely, Himalayas, Jobicy) | On by default |
| 📦 **Amazon** | Set `amazon_location` |
| 📄 **Public Google Sheets** of job listings | Paste the sheet's CSV link |
| 📡 **RSS feeds** from niche job boards | Paste the feed link |
| 🔎 **Adzuna** (local jobs from many sites) | Free API key |
| 🏛️ **USAJOBS** (US federal jobs) | Free API key |

If one source has a problem, the scan keeps going and tells you which one to fix.

---

## 🔒 Your data

- 📁 **Where it lives:** the `data` folder inside `job-scout`
- 💾 **Backup:** copy the `data` folder
- 📤 **Export:** the **Export CSV** button on the board opens in Excel or Google Sheets
- 📥 **Import:** `python server.py --import jobs.csv`
- 🛡️ **Private:** the board only works on your own computer, and your settings and jobs are never included if you share or upload the code

![All jobs, filtered to roles you've applied to](docs/screenshots/all-jobs.png)

---

## ❓ FAQ

**Does it apply to jobs for me?**
No. It finds and organizes jobs, and you decide where to apply.

**Can it search LinkedIn or Indeed?**
No. Those sites don't allow it. But most companies post the same jobs on their own career pages, which Job Scout can read. You can also add any job yourself with the **Create** button.

**Can I use it on my phone?**
Not out of the box. The board runs on your computer.

**I used the spreadsheet version (1.0). How do I switch?**
See *Upgrading from 1.0* in the [changelog](CHANGELOG.txt).

**Something isn't working.**
Make sure `server.py` is still running, and check `config.json` for a missing comma or quote. `python scan.py --selftest` checks that scoring works.

---

## 🛠️ For developers

```
server.py            the board: local web server + CSV import
scan.py              the scanner and fit scoring
jobscout_store.py    storage shared by both (SQLite)
web/                 the board's page
config.example.json  starting settings
sample_job.json      the template job shown on first run
docs/screenshots/    images for this README
data/                your jobs and files, created on first run (not committed)
```

**Adding a job source:** write a function in `scan.py` that returns postings with `company`, `title`, `location`, `url`, `text` and `updated`, add it to `build_tasks()`, and give it an on/off setting in the config. Pull requests welcome!

## 📄 License

[MIT](LICENSE). Free to use, change and share.
