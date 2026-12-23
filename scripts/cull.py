#!/usr/bin/env python3
"""Remove works from every feed: cull.py source:id [source:id ...]

Removes their rows without fetching anything, and records the ids in
scripts/exclude.txt so a later rebuild leaves them out too. Then commit and push.
"""
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(ids):
    catalog = ROOT / "data" / "catalog.csv"
    with open(catalog, encoding="utf-8", newline="") as f:
        header, *rows = list(csv.reader(f))
    source, obj, url = (header.index(k) for k in ("source", "object_id", "image_url"))
    gone = [r for r in rows if f"{r[source]}:{r[obj]}" in ids]
    unknown = set(ids) - {f"{r[source]}:{r[obj]}" for r in gone}
    if unknown:
        sys.exit(f"not in the catalog, nothing changed: {' '.join(sorted(unknown))}")

    with open(catalog, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([header] + [r for r in rows if r not in gone])
    urls = {r[url] for r in gone}
    for feed in ROOT.glob("*.csv"):
        lines = feed.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [ln for ln in lines if next(csv.reader([ln]))[0] not in urls]
        if len(kept) != len(lines):
            feed.write_text("".join(kept), encoding="utf-8")
            print(f"{feed.name}: removed {len(lines) - len(kept)}")
    with open(ROOT / "scripts" / "exclude.txt", "a", encoding="utf-8") as f:
        f.writelines(f"{i}\n" for i in sorted(ids))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(set(sys.argv[1:]))
