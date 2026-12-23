#!/usr/bin/env python3
"""Validate the feed CSVs.

  validate.py            format, duplicates and caption checks, then fetch every image
  validate.py --offline  skip the image requests
  validate.py --base URL validate the published copies at URL/<feed>.csv

Images are requested with OkHttp's default User-Agent, as Aerial Views does, and
decoded in full to catch truncated files.
"""
import concurrent.futures as cf
import csv
import io
import sys
import threading
import time
import urllib.request

from PIL import Image

from build import APP_UA, MAX_BYTES, ROOT, TARGETS

FEEDS = [*TARGETS, "mixed"]
Image.MAX_IMAGE_PIXELS = None
aic_lock = threading.Lock()


def read_feed(name, base):
    if base:
        req = urllib.request.Request(f"{base}/{name}.csv", headers={"User-Agent": APP_UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8")
    else:
        text = (ROOT / f"{name}.csv").read_text(encoding="utf-8")
    return list(csv.reader(io.StringIO(text))), text


def check_image(url):
    if "artic.edu" in url:
        with aic_lock:
            time.sleep(1.0)
    error = ""
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": APP_UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                ctype = r.headers.get("Content-Type", "")
                body = r.read()
            if not ctype.startswith("image/"):
                return url, f"content type {ctype}"
            if len(body) > MAX_BYTES:
                return url, f"{len(body)} bytes"
            img = Image.open(io.BytesIO(body))
            img.draft("RGB", (480, 270))  # fast decode that still reads the whole file
            img.load()
            return url, ""
        except Exception as e:
            error = str(e)
            time.sleep(5 * (attempt + 1))
    return url, error


def main():
    base = sys.argv[sys.argv.index("--base") + 1].rstrip("/") if "--base" in sys.argv else ""
    problems, all_urls, feed_urls = [], set(), {}
    for name in FEEDS:
        rows, text = read_feed(name, base)
        if rows[0] != ["url", "description"]:
            problems.append(f"{name}: bad header")
        body = rows[1:]
        if len(body) != len(text.strip().split("\n")) - 1:
            problems.append(f"{name}: a record spans more than one line")
        for row in body:
            if len(row) != 2 or not row[1].strip():
                problems.append(f"{name}: malformed row {row}")
                continue
            path = row[0].split("?")[0]
            if not row[0].startswith("https://") or not path.endswith(".jpg") or any(c in row[0] for c in ' "'):
                problems.append(f"{name}: unsupported URL {row[0]}")
        urls = [r[0] for r in body]
        captions = [r[1] for r in body]
        for label, values in (("URL", urls), ("caption", captions)):
            for dup in sorted({v for v in values if values.count(v) > 1}):
                problems.append(f"{name}: duplicate {label} {dup}")
        feed_urls[name] = set(urls)
        all_urls |= set(urls)
        print(f"{name}: {len(body)} rows")
    stray = feed_urls["mixed"] - set().union(*(feed_urls[n] for n in TARGETS))
    if stray:
        problems.append(f"mixed: {len(stray)} URLs not in any collection")

    if "--offline" not in sys.argv:
        print(f"fetching {len(all_urls)} unique images...", flush=True)
        with cf.ThreadPoolExecutor(5) as ex:
            failed = [(u, e) for u, e in ex.map(check_image, sorted(all_urls)) if e]
        problems += [f"image failed: {u} ({e})" for u, e in failed]
        print(f"images OK: {len(all_urls) - len(failed)}/{len(all_urls)}")

    print(f"{len(problems)} problem(s)")
    for p in problems:
        print(" -", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
