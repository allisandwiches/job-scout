#!/usr/bin/env python3
"""Job Scout scanner: checks public job boards for roles that match your config and adds them to your board.

Usage:
    python scan.py              # scan and add new matches to the board
    python scan.py --dry-run    # scan and print matches, change nothing
    python scan.py --email      # scan, then email a digest of the new roles
    python scan.py --selftest   # offline test of the scoring rules

Standard library only (Python 3.8+). Settings live in config.json (copy config.example.json to start).
The email password is read from the JOB_SCOUT_SMTP_PASSWORD environment variable.
"""
import argparse
import csv
import html
import json
import os
import re
import smtplib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path

from jobscout_store import Store

HERE = Path(__file__).resolve().parent
UA = {"User-Agent": "Mozilla/5.0 (job-scout personal use)"}


def load_config():
    for name in ("config.json", "config.example.json"):
        p = HERE / name
        if p.exists():
            if name == "config.example.json":
                print("Using config.example.json. Copy it to config.json and edit it for your own search.")
            cfg = json.loads(p.read_text(encoding="utf-8"))
            for k in ("title_include", "title_exclude", "core_titles", "locations_include", "local_locations",
                      "locations_exclude", "exclude_text", "years_limited_titles"):
                cfg[k] = [str(x).lower() for x in cfg.get(k, [])]
            return cfg
    sys.exit("No config.json found. Copy config.example.json to config.json first.")


def _get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def get_json(url, headers=None, timeout=30):
    return json.loads(_get(url, {"Accept": "application/json", **(headers or {})}, timeout))


def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


# ---------- sources: each returns a list of {company, title, location, url, text, updated} ----------
def greenhouse(board):
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
    return [{"company": board, "title": j.get("title", ""), "location": (j.get("location") or {}).get("name", ""),
             "url": j.get("absolute_url", ""), "text": strip_html(j.get("content", "")), "updated": j.get("updated_at", "")}
            for j in d.get("jobs", [])]


def lever(board):
    d = get_json(f"https://api.lever.co/v0/postings/{board}?mode=json")
    return [{"company": board, "title": j.get("text", ""), "location": (j.get("categories") or {}).get("location", "") or "",
             "url": j.get("hostedUrl", ""), "text": j.get("descriptionPlain", "") or "", "updated": str(j.get("createdAt", ""))}
            for j in d]


def ashby(board):
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
    return [{"company": board, "title": j.get("title", ""), "location": j.get("location", "") or "",
             "url": j.get("jobUrl", ""), "text": j.get("descriptionPlain", "") or "", "updated": j.get("publishedAt", "") or ""}
            for j in d.get("jobs", [])]


def amazon(query, loc):
    q = urllib.parse.urlencode({"base_query": query, "loc_query": loc, "result_limit": 50})
    d = get_json(f"https://www.amazon.jobs/en/search.json?{q}")
    return [{"company": "amazon", "title": j.get("title", ""),
             "location": j.get("normalized_location", "") or j.get("location", ""),
             "url": "https://www.amazon.jobs" + j.get("job_path", ""),
             "text": strip_html((j.get("description") or "") + " " + (j.get("basic_qualifications") or "")),
             "updated": j.get("updated_time", "") or j.get("posted_date", "") or ""}
            for j in d.get("jobs", [])]


def parse_sheet(text, src):
    """Reads a public spreadsheet exported as CSV. Column names are mapped in the config entry."""
    cols = {"company": "Company", "title": "Job", "location": "Location", "url": "Link", "date": "Added",
            "date_format": "%Y-%m-%d", **src.get("columns", {})}
    rows = []
    for r in csv.DictReader(text.splitlines()):
        link = (r.get(cols["url"]) or "").strip()
        if not link.startswith("http"):
            continue
        added = (r.get(cols["date"]) or "").strip()
        try:
            added = datetime.strptime(added, cols["date_format"]).strftime("%Y-%m-%d")
        except ValueError:
            added = ""
        rows.append({"company": (r.get(cols["company"]) or "").strip(), "title": (r.get(cols["title"]) or "").strip(),
                     "location": (r.get(cols["location"]) or "").strip(), "url": link,
                     "text": " ".join(str(v) for v in r.values() if v) + f" via {src['name']}", "updated": added})
    return rows


def parse_feed(xml_text, name):
    """Reads an RSS or Atom job feed. Feeds rarely have a location field, so jobs are marked Remote
    unless the config entry gives a location."""
    root = ET.fromstring(xml_text)
    out = []
    atom = "{http://www.w3.org/2005/Atom}"
    for it in root.iter("item"):
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            when = ""
        out.append((title, link, strip_html(it.findtext("description") or ""), when, ""))
    for it in root.iter(atom + "entry"):
        le = it.find(atom + "link")
        out.append(((it.findtext(atom + "title") or "").strip(), (le.get("href") if le is not None else "") or "",
                    strip_html(it.findtext(atom + "summary") or it.findtext(atom + "content") or ""),
                    (it.findtext(atom + "updated") or it.findtext(atom + "published") or "")[:10],
                    (it.findtext(f"{atom}author/{atom}name") or "").strip()))
    jobs = []
    for title, link, desc, when, who in out:
        if not title or not link.startswith("http"):
            continue
        m = re.match(r"(.+?)(?: is hiring |: )(.+?)(?: \(Remote Job\))?$", title)
        company, role = (m.group(1), m.group(2)) if m else (who or name, title)
        jobs.append({"company": company, "title": role, "location": "Remote", "url": link,
                     "text": f"{desc} via {name}", "updated": when})
    return jobs


# Remote-job aggregators with public feeds. A listing must be open to your country (see "country_words").
def _region_ok(where, cfg):
    where = (where or "").strip()
    words = cfg.get("country_words", ["usa", "us", "united states", "north america", "americas", "worldwide", "anywhere", "global"])
    return not where or bool(re.search(r"\b(" + "|".join(map(re.escape, words)) + r")\b", where, re.I))


def remoteok(cfg):
    out = []
    for j in json.loads(_get("https://remoteok.com/api", {"Accept": "application/json"})):
        if not isinstance(j, dict) or not j.get("position") or not _region_ok(j.get("location"), cfg):
            continue
        out.append({"company": j.get("company", ""), "title": j.get("position", ""), "location": "Remote",
                    "url": j.get("url") or j.get("apply_url", ""),
                    "text": f"{strip_html(j.get('description', ''))} {' '.join(j.get('tags') or [])} via RemoteOK",
                    "updated": (j.get("date") or "")[:10]})
    return out


def remotive(cfg):
    out = []
    for j in get_json("https://remotive.com/api/remote-jobs").get("jobs", []):
        if not _region_ok(j.get("candidate_required_location"), cfg):
            continue
        out.append({"company": j.get("company_name", ""), "title": j.get("title", ""), "location": "Remote",
                    "url": j.get("url", ""), "text": f"{strip_html(j.get('description', ''))} via Remotive",
                    "updated": (j.get("publication_date") or "")[:10]})
    return out


def weworkremotely(cfg):
    out = []
    for it in ET.fromstring(_get("https://weworkremotely.com/remote-jobs.rss")).iter("item"):
        company, _, role = (it.findtext("title") or "").strip().partition(": ")
        region = it.findtext("region") or ""
        if not role or not _region_ok(region, cfg):
            continue
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            when = ""
        out.append({"company": company, "title": role, "location": "Remote", "url": (it.findtext("link") or "").strip(),
                    "text": f"{strip_html(it.findtext('description') or '')} via We Work Remotely", "updated": when})
    return out


def himalayas(cfg, pages=10):
    out = []
    for p in range(pages):
        jobs = get_json(f"https://himalayas.app/jobs/api?limit=20&offset={p * 20}").get("jobs", [])
        for j in jobs:
            where = ", ".join(j.get("locationRestrictions") or [])
            if not _region_ok(where, cfg):
                continue
            ts = j.get("pubDate")
            when = datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d") if str(ts or "").isdigit() else str(ts or "")[:10]
            out.append({"company": j.get("companyName", ""), "title": j.get("title", ""), "location": "Remote",
                        "url": j.get("applicationLink") or j.get("guid", ""),
                        "text": f"{strip_html(j.get('description') or j.get('excerpt') or '')} via Himalayas", "updated": when})
        if len(jobs) < 20:
            break
    return out


def jobicy(cfg):
    found = {}
    agg = cfg.get("aggregators", {})
    for tag in agg.get("jobicy_tags", []):
        q = urllib.parse.urlencode({"count": 100, "geo": agg.get("jobicy_geo", "usa"), "tag": tag})
        for j in get_json("https://jobicy.com/api/v2/remote-jobs?" + q).get("jobs", []):
            found.setdefault(j.get("url"), {
                "company": j.get("companyName", ""), "title": j.get("jobTitle", ""), "location": "Remote", "url": j.get("url", ""),
                "text": f"{strip_html(j.get('jobDescription') or j.get('jobExcerpt') or '')} via Jobicy",
                "updated": (j.get("pubDate") or "")[:10]})
    return [v for k, v in found.items() if k]


def adzuna(cfg):
    """Adzuna gathers listings from many job sites, including local ones. Needs a free key."""
    ac = cfg.get("adzuna", {})
    if not ac.get("app_id") or not ac.get("app_key") or not ac.get("where"):
        raise ValueError("add app_id, app_key and where to the adzuna section")
    found = {}
    for what in ac.get("keywords", []):
        q = urllib.parse.urlencode({"app_id": ac["app_id"], "app_key": ac["app_key"], "what_phrase": what,
                                    "where": ac["where"], "distance": ac.get("distance_km", 30),
                                    "max_days_old": min(cfg.get("max_age_days", 30), 30), "results_per_page": 50})
        for j in get_json(f"https://api.adzuna.com/v1/api/jobs/{ac.get('country', 'us')}/search/1?" + q).get("results", []):
            found.setdefault(j.get("redirect_url"), {
                "company": (j.get("company") or {}).get("display_name", ""), "title": strip_html(j.get("title", "")),
                "location": (j.get("location") or {}).get("display_name", ""), "url": j.get("redirect_url", ""),
                "text": f"{strip_html(j.get('description', ''))} {j.get('contract_time') or ''} via Adzuna",
                "updated": (j.get("created") or "")[:10]})
    return [v for k, v in found.items() if k]


def usajobs(cfg):
    """US federal jobs through the free USAJOBS API. Needs a free key from developer.usajobs.gov."""
    uc = cfg.get("usajobs", {})
    if not uc.get("api_key") or not uc.get("email"):
        raise ValueError("add api_key and email to the usajobs section")
    headers = {"Host": "data.usajobs.gov", "User-Agent": uc["email"], "Authorization-Key": uc["api_key"]}
    found = {}
    wheres = [{"RemoteIndicator": "True"}]
    if uc.get("location"):
        wheres.insert(0, {"LocationName": uc["location"], "Radius": uc.get("radius_miles", 40)})
    for kw in uc.get("keywords", []):
        for where in wheres:
            q = urllib.parse.urlencode({"Keyword": kw, "DatePosted": min(cfg.get("max_age_days", 30), 60),
                                        "ResultsPerPage": 250, **where})
            data = get_json("https://data.usajobs.gov/api/search?" + q, headers)
            for it in data.get("SearchResult", {}).get("SearchResultItems", []):
                d = it.get("MatchedObjectDescriptor", {})
                details = (d.get("UserArea") or {}).get("Details") or {}
                remote = bool(details.get("RemoteIndicator"))
                found.setdefault(d.get("PositionURI", ""), {
                    "company": d.get("OrganizationName") or d.get("DepartmentName", "Federal government"),
                    "title": d.get("PositionTitle", ""),
                    "location": "Remote (US)" if remote else d.get("PositionLocationDisplay", ""),
                    "url": d.get("PositionURI", ""),
                    "text": f"{details.get('JobSummary', '')} {d.get('QualificationSummary', '')} via USAJOBS",
                    "updated": (d.get("PublicationStartDate") or "")[:10]})
    return [v for k, v in found.items() if k]


def build_tasks(cfg):
    t = [("greenhouse", b, lambda b=b: greenhouse(b)) for b in cfg.get("greenhouse_boards", [])]
    t += [("lever", b, lambda b=b: lever(b)) for b in cfg.get("lever_boards", [])]
    t += [("ashby", b, lambda b=b: ashby(b)) for b in cfg.get("ashby_boards", [])]
    if cfg.get("amazon_location"):
        t += [("amazon", q, lambda q=q: amazon(q, cfg["amazon_location"])) for q in cfg.get("amazon_queries", [])]
    t += [("sheet", s["name"], lambda s=s: parse_sheet(_get(s["url"]), s)) for s in cfg.get("sheets", [])]
    t += [("feed", f["name"], lambda f=f: parse_feed(_get(f["url"]), f["name"])) for f in cfg.get("rss_feeds", [])]
    agg = cfg.get("aggregators", {})
    for key, label, fn in (("remoteok", "RemoteOK", remoteok), ("remotive", "Remotive", remotive),
                           ("weworkremotely", "We Work Remotely", weworkremotely), ("himalayas", "Himalayas", himalayas),
                           ("jobicy", "Jobicy", jobicy)):
        if agg.get(key):
            t.append(("aggregator", label, lambda fn=fn: fn(cfg)))
    if cfg.get("adzuna", {}).get("enabled"):
        t.append(("adzuna", "Adzuna", lambda: adzuna(cfg)))
    if cfg.get("usajobs", {}).get("enabled"):
        t.append(("usajobs", "USAJOBS", lambda: usajobs(cfg)))
    return t


# ---------- scoring ----------
def years_required(text):
    """Largest 'N years' figure that sits next to the word experience, or None if the posting gives none."""
    found = []
    for m in re.finditer(r"(\d{1,2})\s*(?:\+|-|–|to|or more)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)", text):
        if "experience" in text[max(0, m.start() - 70): m.end() + 70]:
            found.append(max(int(m.group(1)), int(m.group(2) or 0)))
    return max(found) if found else None


def score(job, cfg):
    """Returns (fit 1-10, matched skill areas, explanation) or None if the role is filtered out.
    Fit = title (0-4) + location (0-2) + skills (0-4) - seniority penalty."""
    title, loc, text = job["title"].lower(), job["location"].lower(), (job["text"] or "").lower()
    local = cfg.get("local_locations", [])
    if any(x in title for x in cfg["title_exclude"]):
        return None
    if any(x in title or x in text for x in cfg.get("exclude_text", [])):
        return None
    if not any(x in title for x in cfg["title_include"]):
        return None
    yrs_note = ""
    if any(x in title for x in cfg.get("years_limited_titles", [])):
        yrs = years_required(text)
        if yrs is not None and yrs >= cfg.get("max_years_for_limited_titles", 5):
            return None
        yrs_note = (f" Kept because it asks for {yrs} years of experience." if yrs is not None
                    else " Kept because the posting lists no years of experience; check it before applying.")
    if any(x in loc for x in cfg.get("locations_exclude", [])) and "remote" not in loc and not any(x in loc for x in local):
        return None
    country_only = bool(re.fullmatch(r"\s*(us\s*-\s*)?(united states|usa|us|u\.s\.)(\s*\(remote\))?\s*", loc))
    if loc and not country_only and not any(x in loc for x in cfg["locations_include"] + local):
        return None
    core = [x for x in cfg.get("core_titles", []) if x in title]
    if core:
        tpts, tnote = 4, f"core title ('{core[0]}')"
    else:
        tpts, tnote = 2, f"related title ('{next(x for x in cfg['title_include'] if x in title)}')"
    if loc and any(x in loc for x in local):
        lpts, lnote = 2, f"{job['location']}, in your area"
    elif "remote" in loc or "anywhere" in loc:
        lpts, lnote = 2, "remote"
    elif loc:
        lpts, lnote = 1, f"{job['location']}, country-wide or hybrid; confirm it works for you"
    else:
        lpts, lnote = 1, "no location listed"
    hits = [g for g, kws in cfg.get("skill_groups", {}).items() if any(k.lower() in title or k.lower() in text for k in kws)]
    spts = min(4, len(hits))
    yrs_any = years_required(text)
    senior_words = cfg.get("senior_title_words", ["senior", "sr.", "staff"])
    if any(w in title for w in senior_words) or re.search(r"\bsr\b", title):
        level, lvl_note = -2, " Level -2: senior title."
    elif yrs_any is not None and yrs_any >= cfg.get("senior_years", 5):
        level, lvl_note = -2, f" Level -2: asks for {yrs_any}+ years of experience."
    elif "lead" in title:
        level, lvl_note = -1, " Level -1: lead title is a reach."
    else:
        level, lvl_note = 0, ""
    total = max(1, min(10, tpts + lpts + spts + level))
    reason = (f"Title {tpts}/4: {tnote}. Location {lpts}/2: {lnote}. Skills {spts}/4: "
              + (", ".join(hits) if hits else "none of your skill areas found in the posting") + "."
              + lvl_note + yrs_note + f" Total {total}/10.")
    return total, hits, reason


def age_days(updated):
    u = str(updated or "").strip()
    try:
        d = datetime.fromtimestamp(int(u) / 1000) if u.isdigit() and len(u) >= 12 else datetime.strptime(u[:10], "%Y-%m-%d")
        return (datetime.now() - d).days
    except ValueError:
        return None


# ---------- run ----------
def run(cfg, dry_run=False, send_email=False):
    stamp = f"{datetime.now():%Y-%m-%d %H:%M}"
    postings, errors = [], []
    for kind, name, fn in build_tasks(cfg):
        try:
            got = fn()
            for g in got:
                g.setdefault("source", name)
            print(f"  {kind}:{name}: {len(got)} postings")
            postings += got
        except Exception as e:  # one broken source never stops the scan
            errors.append(f"{kind}:{name} ({type(e).__name__})")
    store = None if dry_run else Store(HERE / "data")
    have = set(cfg.get("skip_urls", [])) | (store.job_links() if store else set())
    names = cfg.get("company_names", {})
    matches = {}
    for j in postings:
        if not j.get("url") or j["url"] in have or j["url"] in matches:
            continue
        age = age_days(j["updated"])
        if age is not None and age > cfg.get("max_age_days", 30):
            continue
        r = score(j, cfg)
        if r and r[0] >= cfg.get("min_score", 5):
            j["fit"], _, j["reason"] = r
            j["company"] = names.get(j["company"], j["company"])
            matches[j["url"]] = j
    new = sorted(matches.values(), key=lambda j: -j["fit"])
    for j in new:
        print(f"  [{j['fit']}/10] {j['title']} - {j['company']} ({j['location'] or 'n/a'})")
        if store:
            posted = j["updated"][:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(j["updated"])) else None
            store.add_job({"role": j["title"], "company": j["company"], "location": j["location"] or None,
                           "link": j["url"], "posted": posted, "fit": j["fit"], "why": j["reason"],
                           "source": j.get("source"), "status": "New"})
    if store:
        store.add_run({"run": stamp, "checked": len(postings), "added": len(new), "failed": ", ".join(errors),
                       "notes": "dry run" if dry_run else ""})
    print(f"\n{len(postings)} postings scanned, {len(new)} new matches{'' if store else ' (dry run, nothing saved)'}.")
    if errors:
        print("Sources that failed (check the name or remove it): " + ", ".join(errors))
    if send_email and new:
        send_digest(cfg, new, len(postings), errors)
    return new


def send_digest(cfg, rows, scanned, errors):
    em = cfg.get("email", {})
    pw = os.environ.get("JOB_SCOUT_SMTP_PASSWORD", "")
    if not em.get("to") or not pw:
        print("Email not sent: set email.to in config.json and the JOB_SCOUT_SMTP_PASSWORD environment variable.")
        return False
    items = "".join(f"<tr><td>{j['fit']}</td><td><a href='{html.escape(j['url'])}'>{html.escape(j['title'])}</a></td>"
                    f"<td>{html.escape(j['company'])}</td><td>{html.escape(j['location'] or '')}</td>"
                    f"<td>{html.escape(j['reason'])}</td></tr>" for j in rows)
    body = (f"<p>{len(rows)} new roles ({scanned} postings scanned).</p>"
            "<table border='1' cellpadding='4' style='border-collapse:collapse'>"
            "<tr><th>Fit</th><th>Role</th><th>Company</th><th>Location</th><th>Why</th></tr>"
            f"{items}</table>" + (f"<p>Sources that failed: {html.escape(', '.join(errors))}</p>" if errors else ""))
    msg = EmailMessage()
    msg["Subject"] = f"Job Scout: {len(rows)} new roles ({datetime.now():%b %d})"
    msg["From"] = em.get("from") or em["to"]
    msg["To"] = em["to"]
    msg.set_content("Open this email in an HTML-capable client to see the table.")
    msg.add_alternative(body, subtype="html")
    host, port, user = em.get("smtp_host", "smtp.gmail.com"), int(em.get("smtp_port", 465)), em.get("smtp_user") or em["to"]
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=30) as s:
                s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls()
                s.login(user, pw)
                s.send_message(msg)
    except Exception as e:
        print(f"Email failed: {type(e).__name__}: {e}")
        return False
    print(f"Email sent to {em['to']}")
    return True


# ---------- self test ----------
TEST_CONFIG = {
    "title_include": ["project manager", "program manager", "coordinator", "analyst"],
    "core_titles": ["project manager"],
    "title_exclude": ["director", "vice president", "intern"],
    "locations_include": ["remote", "hybrid"],
    "local_locations": ["springfield", ", il"],
    "locations_exclude": ["london", "united kingdom", "canada"],
    "exclude_text": ["fluent in japanese"],
    "years_limited_titles": ["program manager"],
    "max_years_for_limited_titles": 5,
    "skill_groups": {"Agile": ["agile", "scrum"], "Jira": ["jira"]},
}


def selftest():
    base = {"company": "x", "url": "u", "text": "Agile team using Jira."}
    cases = [
        ("Project Manager", "Springfield, IL", True),
        ("Project Manager", "Remote - US", True),
        ("Senior Program Manager", "Remote", True),
        ("Operations Coordinator", "Springfield, IL", True),
        ("Software Engineer", "Remote", False),
        ("Director of Projects", "Remote", False),
        ("Project Manager", "Austin, TX", False),
        ("Project Manager", "London, United Kingdom", False),
        ("Project Manager", "US - United States", True),
        ("Data Analyst Intern", "Remote", False),
    ]
    ok = True
    for t, loc, want in cases:
        got = score({**base, "title": t, "location": loc}, TEST_CONFIG) is not None
        print(("PASS" if got == want else "FAIL"), t, "|", loc)
        ok &= got == want
    lang = score({**base, "title": "Project Manager", "location": "Remote", "text": "Must be fluent in Japanese."}, TEST_CONFIG)
    print("PASS" if lang is None else "FAIL", "language requirement filtered")
    ok &= lang is None
    yrs = score({**base, "title": "Program Manager", "location": "Remote", "text": "8+ years of experience required."}, TEST_CONFIG)
    print("PASS" if yrs is None else "FAIL", "years limit on program manager")
    ok &= yrs is None
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Job Scout scanner")
    ap.add_argument("--dry-run", action="store_true", help="print matches without saving them")
    ap.add_argument("--email", action="store_true", help="email a digest of new roles")
    ap.add_argument("--selftest", action="store_true", help="offline test of the scoring rules")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    log = HERE / "data" / "scan.log"
    log.parent.mkdir(exist_ok=True)
    try:
        new = run(load_config(), a.dry_run, a.email)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M} ok, {len(new)} new\n")
    except Exception as e:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M} FAILED: {type(e).__name__}: {e}\n")
        raise
