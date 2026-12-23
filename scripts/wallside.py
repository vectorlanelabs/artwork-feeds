#!/usr/bin/env python3
"""Personal-use collector for thewallside.com. Run it yourself:

    python3 scripts/wallside.py --all             # every page in the sitemaps (hours)
    python3 scripts/wallside.py                   # the cards on the front page
    python3 scripts/wallside.py saved.html        # the cards in a page you saved
    python3 scripts/wallside.py --only sea,winter # cards mentioning a word

It writes wallside.csv (Aerial Views format) plus wallside.html to look through.
It obeys robots.txt. With --all it pauses between pages; stop it with Ctrl-C and
run it again to carry on (delete .cache/wallside.jsonl to start over). Read the site's terms first:
https://thewallside.com/legal/terms/
"""
import argparse
import csv
import html
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser

SITE = "https://thewallside.com"
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
ROOT = pathlib.Path(__file__).resolve().parent.parent
IMAGE = re.compile(r"\.(jpe?g|png|webp)$", re.I)
# A title filter only catches the obvious. Look through wallside.html before using the feed.
UNWANTED = re.compile(r"\b(christ|jesus|madonna|virgin|saint|st\.|holy|angel|crucifixion|nativity|"
                      r"annunciation|nude|bathers?|venus|nymphs?|still[ -]life)\b", re.I)


# Translations live under /de/, /ja/, /zh-Hans/ and so on; they repeat the English pages.
TRANSLATED = re.compile(r"^/(?!en/)[a-z]{2}(-(Hans|Hant|[A-Z]{2}))?(/|$)")


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("data-preview-src"):
            self.cards.append(a)


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


def crawl(site, robots, delay):
    """Return the cards from every sitemap page, remembering pages already read."""
    def allowed(url):
        return url.startswith(site + "/") and robots.can_fetch(AGENT, url)

    queue, seen, pages = list(robots.site_maps() or [site + "/sitemap.xml"]), set(), []
    while queue:
        url = queue.pop(0)
        if url in seen or not allowed(url):
            continue
        seen.add(url)
        time.sleep(delay)
        try:
            sitemap = get(url)
        except urllib.error.HTTPError as e:
            if e.code not in (403, 429):
                raise
            print(f"The site answered {e.code}: it is refusing this script. Keeping what was already saved.")
            pages = []
            break
        for loc in map(html.unescape, re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap)):
            (queue if loc.endswith(".xml") else pages).append(loc)

    state = ROOT / ".cache" / "wallside.jsonl"
    state.parent.mkdir(exist_ok=True)
    done = {}
    if state.exists():
        for line in state.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            done[entry["page"]] = entry["cards"]
    todo = [p for p in dict.fromkeys(pages) if p not in done and allowed(p)
            and not TRANSLATED.match(urllib.parse.urlparse(p).path)]
    print(f"{len(todo)} pages to read (about {len(todo) * delay / 3600:.1f} hours)")
    try:
        with open(state, "a", encoding="utf-8") as log:
            for n, page in enumerate(todo, 1):
                time.sleep(delay)
                try:
                    parser = Cards()
                    parser.feed(get(page))
                except urllib.error.HTTPError as e:
                    if e.code in (403, 429):
                        print(f"The site answered {e.code}, so stopping here.")
                        break
                    continue
                except OSError as e:
                    print(f"skipped {page}: {e}")
                    continue
                done[page] = parser.cards
                log.write(json.dumps({"page": page, "cards": parser.cards}) + "\n")
                log.flush()
                if n % 25 == 0:
                    found = len({c["data-preview-src"] for cards in done.values() for c in cards})
                    print(f"{n}/{len(todo)} pages, {found} different works so far")
    except KeyboardInterrupt:
        print("\nStopped; run it again to carry on.")
    return [c for cards in done.values() for c in cards]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", nargs="?", help="a saved .html file (default: fetch the front page)")
    ap.add_argument("--only", help="comma-separated words; keep cards mentioning any of them")
    ap.add_argument("--all", action="store_true", help="read every page in the sitemaps")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between pages with --all (default 2)")
    ap.add_argument("--site", default=SITE, help=argparse.SUPPRESS)
    args = ap.parse_args()

    parser = Cards()
    if args.page:
        parser.feed(pathlib.Path(args.page).read_text(encoding="utf-8", errors="replace"))
    else:
        robots = urllib.robotparser.RobotFileParser()
        robots.parse(get(args.site + "/robots.txt").splitlines())
        if args.all:
            parser.cards = crawl(args.site, robots, max(args.delay, robots.crawl_delay(AGENT) or 0))
        elif robots.can_fetch(AGENT, args.site + "/"):
            parser.feed(get(args.site + "/"))
        else:
            sys.exit("robots.txt does not allow this.")
    words = [w.strip().lower() for w in (args.only or "").split(",") if w.strip()]
    listed = (ROOT / "scripts" / "exclude.txt")
    excluded = {line.split("#")[0].strip() for line in listed.read_text(encoding="utf-8").splitlines()} if listed.exists() else set()
    works, seen = [], set()
    for card in parser.cards:
        image = urllib.parse.urljoin(SITE, card["data-preview-src"])
        title = card.get("data-preview-title") or ""
        meta = (card.get("data-preview-meta") or "").split(" · ")  # artist, year, size, museum
        caption = " — ".join(filter(None, [title, ", ".join(meta[:2])]))
        text = f"{title} {' '.join(meta)} {card.get('data-preview-slug') or ''}"
        if (image in seen or "/original/" not in image  # skips the site's own adverts
                or "wallside:" + image.rsplit("/", 1)[-1] in excluded or not IMAGE.search(urllib.parse.urlparse(image).path)
                or UNWANTED.search(text) or (words and not any(w in text.lower() for w in words))):
            continue
        seen.add(image)
        works.append((image, caption))

    print(f"{len(parser.cards)} cards found, {len(works)} kept")
    if not works:
        sys.exit("Nothing to write.")

    with open(ROOT / "wallside.csv", "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["url", "description"])
        out.writerows(works)
    cards = "".join(f'<figure style="display:inline-block;width:320px"><img loading="lazy" width="320" '
                    f'src="{html.escape(i)}"><figcaption>{html.escape(c)}</figcaption></figure>'
                    for i, c in works)
    (ROOT / "wallside.html").write_text(f'<meta charset="utf-8">{cards}', encoding="utf-8")
    print("Wrote wallside.csv; open wallside.html to check the pictures.")


if __name__ == "__main__":
    main()