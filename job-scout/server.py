#!/usr/bin/env python3
"""Job Scout board: serves the dashboard at http://localhost:8000 and stores everything locally.

Usage:
    python server.py                      # start the board (opens your browser)
    python server.py --port 8080          # use another port
    python server.py --no-browser         # don't open a browser tab
    python server.py --import board.csv   # import a CSV exported from the board, then exit

Standard library only (Python 3.8+). Data lives in ./data (jobscout.db + files/).
"""
import argparse
import csv
import json
import re
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from jobscout_store import ALLOWED_TYPES, MAX_FILE_BYTES, Store

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
DATA = HERE / "data"
COLLECTIONS = {"jobs", "runs"}
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/index.html": ("index.html", "text/html; charset=utf-8"),
          "/local-bridge.js": ("local-bridge.js", "text/javascript; charset=utf-8")}


def load_config():
    for name in ("config.json", "config.example.json"):
        p = HERE / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


def board_settings(cfg):
    b = cfg.get("board", {})
    return {
        "title": b.get("title", "Job Search"),
        "subtitle": b.get("subtitle", "Roles I'm tracking"),
        "local_label": b.get("local_label", "Local"),
        "local_locations": cfg.get("local_locations", []),
        "scan_note": b.get("scan_note", "run scan.py on a schedule"),
    }


def seed_template(store):
    """On first start, add one example job so the board isn't empty."""
    if store.count("jobs"):
        return
    p = HERE / "sample_job.json"
    if p.exists():
        store.add_job(json.loads(p.read_text(encoding="utf-8")))


class Handler(BaseHTTPRequestHandler):
    store = None
    settings = {}
    server_version = "JobScout/1.0"

    def log_message(self, fmt, *args):  # quieter console: only errors
        if args and str(args[1]).startswith(("4", "5")):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------- helpers ----------
    def _local_only(self):
        """Refuse requests whose Host isn't this computer (guards against DNS-rebinding tricks)."""
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        if host in ("localhost", "127.0.0.1", "::1"):
            return True
        self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
        return False

    def _send(self, status, body=None, ctype="application/json; charset=utf-8", extra=None):
        data = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _body(self, limit=MAX_FILE_BYTES + 1024):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            return None
        return self.rfile.read(n) if n else b""

    def _route(self):
        parts = [unquote(p) for p in urlparse(self.path).path.split("/") if p]
        return parts

    # ---------- GET ----------
    def do_GET(self):
        if not self._local_only():
            return
        path = urlparse(self.path).path
        if path in STATIC:
            name, ctype = STATIC[path]
            return self._send(HTTPStatus.OK, (WEB / name).read_bytes(), ctype)
        p = self._route()
        if p == ["api", "settings"]:
            return self._send(HTTPStatus.OK, self.settings)
        if len(p) == 3 and p[:2] == ["api", "collections"] and p[2] in COLLECTIONS:
            return self._send(HTTPStatus.OK, {"rev": self.store.rev(), "docs": self.store.list(p[2])})
        if len(p) == 2 and p[0] == "_blob":
            a = self.store.get_asset(p[1])
            if not a:
                return self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            safe = re.sub(r'[^\w.\- ]', "_", a["name"])
            return self._send(HTTPStatus.OK, a["path"].read_bytes(), a["type"],
                              {"Content-Disposition": f'attachment; filename="{safe}"'})
        self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    # ---------- writes ----------
    def _write_doc(self, merge):
        p = self._route()
        if not (len(p) == 4 and p[:2] == ["api", "collections"] and p[2] in COLLECTIONS and p[3]):
            return self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        raw = self._body(limit=2 * 1024 * 1024)
        try:
            data = json.loads(raw or b"{}")
            assert isinstance(data, dict)
        except (ValueError, AssertionError):
            return self._send(HTTPStatus.BAD_REQUEST, {"error": "bad_json"})
        if merge:
            if not self.store.update(p[2], p[3], data):
                return self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        else:
            self.store.set(p[2], p[3], data)
        self._send(HTTPStatus.OK, {"ok": True})

    def do_PUT(self):
        if self._local_only():
            self._write_doc(merge=False)

    def do_PATCH(self):
        if self._local_only():
            self._write_doc(merge=True)

    def do_POST(self):
        if not self._local_only():
            return
        if self._route() != ["api", "assets"]:
            return self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        mime = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if mime not in ALLOWED_TYPES:
            return self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "unsupported_type"})
        data = self._body()
        if data is None:
            return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too_large"})
        name = unquote(self.headers.get("X-Filename") or "document")[:200]
        self._send(HTTPStatus.OK, self.store.add_asset(name, mime, data))

    def do_DELETE(self):
        if not self._local_only():
            return
        p = self._route()
        if len(p) == 3 and p[:2] == ["api", "assets"]:
            self.store.delete_asset(p[2])
            return self._send(HTTPStatus.OK, {"ok": True})
        self._send(HTTPStatus.NOT_FOUND, {"error": "not_found"})


# ---------- CSV import (from the board's Export CSV button) ----------
def import_csv(store, path):
    """Adds every row of a board CSV export. Rows whose link is already on the board are skipped."""
    have = store.job_links()
    used = {d["data"].get("n") for d in store.list("jobs")}
    added = 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            g = lambda k: (r.get(k) or "").strip() or None  # noqa: E731
            if not g("Role") and not g("Company"):
                continue
            if g("Link") and g("Link") in have:
                continue
            m = re.match(r"JOB-(\d+)$", g("Key") or "")
            n = int(m.group(1)) if m and int(m.group(1)) not in used else None
            rnd = g("Interview round") or ""
            rm = re.search(r"Round (\d)", rnd)
            fit = g("Fit")
            doc = {"status": g("Status") or "New", "fit": int(float(fit)) if fit else None,
                   "role": g("Role"), "company": g("Company"), "location": g("Location"), "link": g("Link"),
                   "posted": g("Posted"), "pay": g("Pay"), "source": g("Source"), "applied": g("Date applied"),
                   "closed": g("Date closed"), "notes": g("Notes"), "why": g("Why it fits"),
                   "round": int(rm.group(1)) if rm else None, "interviewed": bool(rnd),
                   "found": g("Found")}
            for col, key in (("Resume", "resumeLink"), ("Cover letter", "coverLink")):
                link = g(col) or ""
                if link.startswith("http") and "/_blob/" not in link:
                    doc[key] = link  # uploaded files can't come along; download and re-attach them
            if n:
                doc["n"] = n
            used.add(int(store.add_job({k: v for k, v in doc.items() if v is not None}).split("-")[1]))
            added += 1
    print(f"Imported {added} jobs from {path}")


def main():
    ap = argparse.ArgumentParser(description="Job Scout local board")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--import", dest="import_csv", metavar="CSV")
    a = ap.parse_args()
    store = Store(DATA)
    if a.import_csv:
        import_csv(store, a.import_csv)
        return
    seed_template(store)
    Handler.store = store
    Handler.settings = board_settings(load_config())
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}/"
    print(f"Job Scout board running at {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
