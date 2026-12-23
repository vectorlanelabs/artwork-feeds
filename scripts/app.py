#!/usr/bin/env python3
"""Local app for managing the feeds. Changes are saved, committed and pushed for you.

    python3 scripts/app.py            # run it (opens your browser)
    python3 scripts/app.py --install  # make "Artwork Feeds.app" in ~/Applications

It listens on 127.0.0.1 only.
"""
import csv
import io
import json
import os
import pathlib
import plistlib
import re
import secrets
import shlex
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import build
from review import thumb

ROOT = build.ROOT
PORT = int(os.environ.get("ARTWORK_PORT", 8737))
HOST = f"127.0.0.1:{PORT}"
TOKEN = secrets.token_urlsafe(16)
CATALOG = ROOT / "data" / "catalog.csv"
EXCLUDE = ROOT / "scripts" / "exclude.txt"
NAMES = {"mixed": "Everything", "favorites": "Favorites", "wallside": "Wallside",
         "landscapes": "Classical landscapes", "impressionism": "Impressionism",
         "masterpieces": "Notable paintings", "seascapes": "Seascapes and ships",
         "rijksmuseum": "Rijksmuseum", "japanese": "Japanese", "winter": "Winter and snow"}
COLUMNS = ["feed", "caption", "source", "object_id", "museum_page", "image_url", "width", "height", "license"]

files = threading.Lock()  # guards the CSVs
git_lock = threading.Lock()
changes = []  # descriptions of saved changes not yet committed
status = {"sync": "Starting…", "job": ""}
timer = None


# ------------------------------------------------------------------ files
def rows(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save(path, text):
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(text, encoding="utf-8", newline="")
        temp.replace(path)


def feed_text(pairs):
    lines = ["url,description"]
    for url, caption in pairs:
        url = f'"{url}"' if "," in url else url
        lines.append(f'{url},"{caption.replace(chr(34), chr(34) * 2)}"')
    return "\n".join(lines) + "\n"


def write_museum_feeds(catalog):
    """The catalog is the master list: every museum feed and mixed.csv come from it."""
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(catalog)
    save(CATALOG, out.getvalue())
    for name in build.TARGETS:
        save(ROOT / f"{name}.csv", feed_text((r["image_url"], r["caption"]) for r in catalog if r["feed"] == name))
    urls, captions, mixed = set(), set(), []
    for r in catalog:
        if r["image_url"] not in urls and r["caption"] not in captions:
            urls.add(r["image_url"])
            captions.add(r["caption"])
            mixed.append((r["image_url"], r["caption"]))
    # keep the published order, so a change shows up as only the lines that changed
    order = {r["url"]: i for i, r in enumerate(rows(ROOT / "mixed.csv"))}
    mixed.sort(key=lambda entry: order.get(entry[0], len(order)))
    save(ROOT / "mixed.csv", feed_text(mixed))


def write_list(name, entries):
    save(ROOT / f"{name}.csv", feed_text((r["url"], r["description"]) for r in entries))


def work_id(url, catalog):
    for r in catalog:
        if r["image_url"] == url:
            return f"{r['source']}:{r['object_id']}"
    return "wallside:" + url.rsplit("/", 1)[-1]


def works(name):
    stars = {r["url"] for r in rows(ROOT / "favorites.csv")}
    return [{"url": r["url"], "caption": r["description"], "favorite": r["url"] in stars,
             "thumb": r["url"] if "thewallside" in r["url"] else thumb(r["url"])}
            for r in rows(ROOT / f"{name}.csv")]


def set_favorite(url, on):
    with files:
        entries = rows(ROOT / "favorites.csv")
        known = {r["url"]: r["description"] for n in ("mixed", "wallside", "favorites")
                 for r in rows(ROOT / f"{n}.csv")}
        have = any(r["url"] == url for r in entries)
        if on and not have and url in known:
            entries.append({"url": url, "description": known[url]})
        elif not on:
            entries = [r for r in entries if r["url"] != url]
        write_list("favorites", entries)
    note("favorite added" if on else "favorite removed")


def remove(url):
    """Take a work out of every feed and keep it from coming back."""
    with files:
        catalog = rows(CATALOG)
        key = work_id(url, catalog)
        caption = next((r["description"] for n in ("mixed", "wallside", "favorites")
                        for r in rows(ROOT / f"{n}.csv") if r["url"] == url), "")
        with open(EXCLUDE, "a", encoding="utf-8") as f:
            f.write(f"{key}  # {' '.join(caption.split())}\n")
        write_museum_feeds([r for r in catalog if r["image_url"] != url])
        for name in ("favorites", "wallside"):
            if (ROOT / f"{name}.csv").exists():
                write_list(name, [r for r in rows(ROOT / f"{name}.csv") if r["url"] != url])
    note(f"removed {caption[:60]}")


# ------------------------------------------------------------------ git
def git(*args, check=True):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, env=env, timeout=120)
    if check and result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip().splitlines()[-1])
    return result.stdout.strip()


def data_paths():
    paths = [p.name for p in ROOT.glob("*.csv")] + ["data/catalog.csv", "scripts/exclude.txt"]
    return [p for p in paths if (ROOT / p).exists()]


def push():
    try:
        git("push", "-q")
    except RuntimeError:  # GitHub has something newer, e.g. an upload from the website
        try:
            git("pull", "--rebase", "--autostash", "-q")
        except RuntimeError:
            git("rebase", "--abort", check=False)
            raise
        git("push", "-q")


def sync():
    with git_lock:
        status["sync"] = "Syncing to GitHub…"
        try:
            with files:
                paths, done = data_paths(), list(dict.fromkeys(changes))
                git("add", "--", *paths)
                if git("diff", "--cached", "--name-only", "--", *paths):
                    message = ", ".join(done[:3]) + (f" and {len(done) - 3} more" if len(done) > 3 else "")
                    git("commit", "-q", "-m", "App: " + (message or "update feeds"), "--", *paths)
                changes.clear()
            push()
            status["sync"] = "Synced with GitHub"
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            status["sync"] = f"Not synced: {e}"


def note(change):
    """Sync a few seconds after the last change, so a run of clicks is one commit."""
    global timer
    changes.append(change)
    status["sync"] = "Saved. Syncing shortly…"
    if timer:
        timer.cancel()
    timer = threading.Timer(5, sync)
    timer.start()


def undo():
    if changes:
        sync()
    with git_lock:
        if not git("log", "-1", "--format=%s").startswith("App: "):
            status["sync"] = "Nothing from this app to undo"
            return
        git("revert", "--no-edit", "HEAD")
        push()
        status["sync"] = "Last change undone and synced"


def start_up():
    try:
        with git_lock:
            git("pull", "--rebase", "--autostash", "-q")
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        status["sync"] = f"Could not check GitHub: {e}"
        return
    sync()


# ------------------------------------------------------------------ museums
def top_up(name):
    """Fill a feed back to its target. Works already in it are never dropped."""
    try:
        if not (build.CACHE / "candidates.json").exists():
            status["job"] = "Downloading the museum lists (this can take a long time)…"
            subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch.py")], check=True)
        status["job"] = f"Looking for more works for {NAMES[name]}…"
        candidates = json.loads((build.CACHE / "candidates.json").read_text())
        excluded = {line.split("#")[0].strip() for line in EXCLUDE.read_text(encoding="utf-8").splitlines()}
        chosen = build.select(candidates, name, excluded)
        with files:
            catalog = rows(CATALOG)
            here = [r for r in catalog if r["feed"] == name]
            seen = {r["image_url"] for r in here} | {r["caption"] for r in here}
            new = [c for c in chosen if c["url"] not in seen and build.caption(c) not in seen]
            new = new[:max(0, build.TARGETS[name] - len(here))]
            catalog += [dict(zip(COLUMNS, [name, build.caption(c), c["source"], c["id"], c["page"], c["url"],
                                           c["w"], c["h"], "CC0 / public domain"])) for c in new]
            write_museum_feeds(catalog)
        status["job"] = f"Added {len(new)} works to {NAMES[name]}."
        status["new"] = [c["url"] for c in new]
        if new:
            note(f"added {len(new)} works to {name}")
    except Exception as e:  # shown in the app rather than lost in a log
        status["job"] = f"Could not add works: {e}"
    finally:
        status["busy"] = False


# ------------------------------------------------------------------ web
def state():
    remote = git("remote", "get-url", "origin")
    found = re.search(r"github\.com[:/](.+?)(\.git)?/?$", remote)
    feeds = []
    for name in NAMES:
        if (ROOT / f"{name}.csv").exists():
            feeds.append({"id": name, "name": NAMES[name], "count": len(rows(ROOT / f"{name}.csv")),
                          "link": f"https://raw.githubusercontent.com/{found[1]}/main/{name}.csv" if found else "",
                          "target": build.TARGETS.get(name, 0)})
    return {"feeds": feeds, **status}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json", code=200):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.reply("forbidden", "text/plain", 403)
        if self.path == "/":
            page = (ROOT / "scripts" / "app.html").read_text(encoding="utf-8")
            return self.reply(page.replace("__TOKEN__", TOKEN), "text/html")
        if self.path == "/api/ping":
            return self.reply("artwork-feeds", "text/plain")
        if self.path == "/api/state":
            return self.reply(state())
        name = self.path.removeprefix("/api/feed/")
        if name in NAMES:
            return self.reply(works(name))
        self.reply("not found", "text/plain", 404)

    def do_POST(self):
        # the token stops other web pages from driving the app
        if self.headers.get("Host") != HOST or self.headers.get("X-Token") != TOKEN:
            return self.reply("forbidden", "text/plain", 403)
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        try:
            if self.path == "/api/favorite":
                set_favorite(data["url"], data["on"])
            elif self.path == "/api/remove":
                remove(data["url"])
            elif self.path == "/api/topup" and data["feed"] in build.TARGETS and not status.get("busy"):
                status.update(busy=True, new=[])
                threading.Thread(target=top_up, args=(data["feed"],)).start()
            elif self.path == "/api/sync":
                sync()
            elif self.path == "/api/undo":
                undo()
            elif self.path == "/api/quit":
                if timer:
                    timer.cancel()
                sync()
                threading.Thread(target=self.server.shutdown).start()
        except Exception as e:
            status["sync"] = f"Something went wrong: {e}"
        self.reply(state())

    def log_message(self, *args):
        pass


def install():
    app = pathlib.Path.home() / "Applications" / "Artwork Feeds.app" / "Contents"
    (app / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Artwork Feeds", "CFBundleIdentifier": "local.artwork-feeds",
        "CFBundleExecutable": "run", "CFBundlePackageType": "APPL", "LSUIElement": True}))
    run = app / "MacOS" / "run"
    # apps started from Finder get a minimal PATH, so keep the one that works now
    # The launcher must exit at once: macOS cannot "reopen" a running shell script, and
    # reports the app as not open. The server carries on in the background.
    run.write_text(f"""#!/bin/sh
export PATH={shlex.quote(os.environ["PATH"])}
mkdir -p "$HOME/Library/Logs"
nohup {shlex.quote(sys.executable)} {shlex.quote(str(ROOT / "scripts" / "app.py"))} >>"$HOME/Library/Logs/artwork-feeds.log" 2>&1 &
""")
    run.chmod(0o755)
    print("Installed", app.parent)


def main():
    if "--install" in sys.argv:
        return install()
    url = f"http://{HOST}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        with urllib.request.urlopen(url + "api/ping", timeout=5) as r:
            if r.read() != b"artwork-feeds":
                sys.exit(f"Port {PORT} is used by another program.")
        return webbrowser.open(url)  # already running
    threading.Thread(target=start_up).start()
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    server.serve_forever()


if __name__ == "__main__":
    main()
