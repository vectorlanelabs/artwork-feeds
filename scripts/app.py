#!/usr/bin/env python3
"""Backend and installer for the Artwork Feeds Mac app (the window is app.swift).

    python3 scripts/app.py --install  # build "Artwork Feeds.app" in ~/Applications

The app runs this file and talks to it in JSON, one line per request and reply.
Changes are saved, committed and pushed for you.
"""
import csv
import io
import json
import os
import pathlib
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import threading

import build
from review import thumb

ROOT = build.ROOT
CATALOG = ROOT / "data" / "catalog.csv"
EXCLUDE = ROOT / "scripts" / "exclude.txt"
NAMES = {"mixed": "Everything", "favorites": "Favorites", "vangogh": "Van Gogh", "wallside": "Wallside",
         "landscapes": "Classical landscapes", "impressionism": "Impressionism",
         "masterpieces": "Notable paintings", "seascapes": "Seascapes and ships",
         "rijksmuseum": "Rijksmuseum", "japanese": "Japanese", "winter": "Winter and snow"}
COLUMNS = ["feed", "caption", "source", "object_id", "museum_page", "image_url", "width", "height", "license"]

files = threading.Lock()  # guards the CSVs
git_lock = threading.Lock()
changes = []  # descriptions of saved changes not yet committed
status = {"sync": "Starting…", "job": ""}
timer = None


def custom_feeds():
    """Feeds made from searches: any other CSV in the folder."""
    return sorted(p.stem for p in ROOT.glob("*.csv") if p.stem not in NAMES)


def lists():
    """Feeds that are plain lists, not built from the catalog."""
    return ["wallside", "vangogh", *custom_feeds(), "favorites"]


def title(name):
    return NAMES.get(name) or name.replace("-", " ").capitalize()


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


def write_tv_feeds():
    """A JSON copy of every feed for the TV: Aerial Views shows a photo's title from JSON, not from CSV."""
    names = {p.stem for p in ROOT.glob("*.csv")}
    for name in names:
        photos = [{"url-1080": r["url"], "url-4K": r["url"], "title": r["description"]}
                  for r in rows(ROOT / f"{name}.csv")]
        folder = ROOT / "tv" / name
        folder.mkdir(parents=True, exist_ok=True)
        save(folder / "entries.json", json.dumps({"photos": photos}, ensure_ascii=False, indent=1) + "\n")
    for folder in (ROOT / "tv").glob("*"):
        if folder.name not in names:
            shutil.rmtree(folder)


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
        known = {r["url"]: r["description"] for n in ("mixed", *lists())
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
        caption = next((r["description"] for n in ("mixed", *lists())
                        for r in rows(ROOT / f"{n}.csv") if r["url"] == url), "")
        with open(EXCLUDE, "a", encoding="utf-8") as f:
            f.write(f"{key}  # {' '.join(caption.split())}\n")
        write_museum_feeds([r for r in catalog if r["image_url"] != url])
        for name in lists():
            if (ROOT / f"{name}.csv").exists():
                write_list(name, [r for r in rows(ROOT / f"{name}.csv") if r["url"] != url])
    note(f"removed {caption[:60]}")


def new_feed(name, urls):
    """Save the given works as their own feed. Returns its id."""
    slug = re.sub(r"[^a-z0-9]+", "-", build.plain(name)).strip("-")
    if not slug:
        raise ValueError("Give the feed a name with some letters or numbers.")
    with files:
        if slug in NAMES or (ROOT / f"{slug}.csv").exists():
            raise ValueError(f"There is already a feed called {title(slug)}.")
        known = {r["url"]: r["description"] for n in ("mixed", *lists()) for r in rows(ROOT / f"{n}.csv")}
        write_list(slug, [{"url": u, "description": known[u]} for u in dict.fromkeys(urls) if u in known])
    note(f"new feed {slug}")
    return slug


def delete_feed(name):
    if name in custom_feeds():
        with files:
            (ROOT / f"{name}.csv").unlink()
        note(f"deleted feed {name}")


# ------------------------------------------------------------------ git
def git(*args, check=True):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, env=env, timeout=120)
    if check and result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip().splitlines()[-1])
    return result.stdout.strip()


def data_paths():
    paths = [p.name for p in ROOT.glob("*.csv")] + ["data/catalog.csv", "scripts/exclude.txt"]
    paths += [str(p.relative_to(ROOT)) for p in ROOT.glob("tv/*/entries.json")]
    deleted = git("ls-files", "--deleted", "--", "*.csv", "tv").splitlines()
    return [p for p in paths if (ROOT / p).exists()] + deleted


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
                write_tv_feeds()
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
            subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch.py")], check=True, stdout=sys.stderr)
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


# ------------------------------------------------------------------ app
def state():
    remote = git("remote", "get-url", "origin")
    found = re.search(r"github\.com[:/](.+?)(\.git)?/?$", remote)
    feeds = []
    for name in [*NAMES, *custom_feeds()]:
        if (ROOT / f"{name}.csv").exists():
            feeds.append({"id": name, "name": title(name), "custom": name not in NAMES, "count": len(rows(ROOT / f"{name}.csv")),
                          "link": f"https://raw.githubusercontent.com/{found[1]}/main/tv/{name}/entries.json" if found else "",
                          "target": build.TARGETS.get(name, 0)})
    return {"feeds": feeds, **status}


def handle(request):
    cmd = request["cmd"]
    if cmd == "feed" and request["feed"] in [*NAMES, *custom_feeds()]:
        return {"works": works(request["feed"])}
    if cmd == "new_feed":
        try:
            created = new_feed(request["name"], request["urls"])
            return {**state(), "created": created}  # list the feeds after it exists
        except ValueError as e:
            return {**state(), "problem": str(e)}
    if cmd == "delete_feed":
        delete_feed(request["feed"])
    elif cmd == "favorite":
        set_favorite(request["url"], request["on"])
    elif cmd == "remove":
        remove(request["url"])
    elif cmd == "topup" and request["feed"] in build.TARGETS and not status.get("busy"):
        status.update(busy=True, new=[])
        threading.Thread(target=top_up, args=(request["feed"],)).start()
    elif cmd == "sync":
        sync()
    elif cmd == "undo":
        undo()
    return state()


def serve():
    replies, sys.stdout = sys.stdout, sys.stderr  # progress messages must not mix with replies
    threading.Thread(target=start_up).start()
    for line in sys.stdin:
        request = json.loads(line)
        try:
            answer = handle(request)
        except Exception as e:  # shown in the app
            status["sync"] = f"Something went wrong: {e}"
            answer = state()
        print(json.dumps({**answer, "id": request["id"]}), file=replies, flush=True)
    # the app has closed: publish whatever is still waiting
    if timer:
        timer.cancel()
    sync()


def install():
    app = pathlib.Path.home() / "Applications" / "Artwork Feeds.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    # without a target the compiler may build for a newer macOS than this one
    subprocess.run(["swiftc", "-O", "-parse-as-library", "-target", f"{platform.machine()}-apple-macosx14.0", str(ROOT / "scripts" / "app.swift"),
                    "-o", str(app / "Contents" / "MacOS" / "ArtworkFeeds")], check=True)
    iconset = app / "Contents" / "Resources" / "icon.iconset"
    iconset.mkdir(parents=True)
    for size in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            subprocess.run(["sips", "-z", str(size * scale), str(size * scale), str(ROOT / "scripts" / "icon.png"),
                            "--out", str(iconset / f"icon_{size}x{size}{suffix}.png")], check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(iconset.parent / "icon.icns")], check=True)
    shutil.rmtree(iconset)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Artwork Feeds", "CFBundleIdentifier": "local.artwork-feeds",
        "CFBundleExecutable": "ArtworkFeeds", "CFBundlePackageType": "APPL", "CFBundleIconFile": "icon", "NSHighResolutionCapable": True,
        # apps started from Finder get a minimal PATH, so keep the one that works now
        "Python": sys.executable, "Script": str(ROOT / "scripts" / "app.py"), "Path": os.environ["PATH"]}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    print("Installed", app)


if __name__ == "__main__":
    install() if "--install" in sys.argv else serve()
