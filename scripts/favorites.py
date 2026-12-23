#!/usr/bin/env python3
"""Pick your favorite works and save them as their own feed, favorites.csv.

    python3 scripts/favorites.py            # open the picker page
    python3 scripts/favorites.py ID [ID...] # write favorites.csv (the page gives you this command)

The page starts with your current favorites already picked, so the command it
gives is always the whole list.
"""
import csv
import html
import pathlib
import sys
import webbrowser

from review import thumb

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def all_works():
    works = {}
    for r in read(ROOT / "data" / "catalog.csv"):
        key = f"{r['source']}:{r['object_id']}"
        work = works.setdefault(key, {"url": r["image_url"], "caption": r["caption"], "feeds": []})
        work["feeds"].append(r["feed"])
    if (ROOT / "wallside.csv").exists():
        for r in read(ROOT / "wallside.csv"):
            key = "wallside:" + r["url"].rsplit("/", 1)[-1]
            works[key] = {"url": r["url"], "caption": r["description"], "feeds": ["wallside"]}
    if (ROOT / "vangogh.csv").exists():
        listed = {w["url"]: w for w in works.values()}
        for r in read(ROOT / "vangogh.csv"):
            if r["url"] in listed:
                listed[r["url"]]["feeds"].append("vangogh")
            else:
                works["vangogh:" + r["url"].split("/iiif/")[-1].rsplit("/original/")[-1].replace(" ", "")] = {
                    "url": r["url"], "caption": r["description"], "feeds": ["vangogh"]}
    return works


def save(works, ids):
    unknown = [i for i in ids if i not in works]
    if unknown:
        sys.exit(f"Unknown id(s), nothing written: {' '.join(unknown)}")
    with open(ROOT / "favorites.csv", "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["url", "description"])
        out.writerows((works[i]["url"], works[i]["caption"]) for i in dict.fromkeys(ids))
    print(f"favorites.csv: {len(set(ids))} works")


PAGE = """<!doctype html><meta charset="utf-8"><title>Pick favorites</title>
<style>
body{font:14px system-ui;background:#111;color:#ddd;margin:0;padding:0 16px}
header{position:sticky;top:0;background:#111;padding:12px 0;z-index:1}
input{width:60%%;font:13px monospace;padding:6px}button{margin:0 4px 6px 0;padding:4px 10px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
figure{margin:0;cursor:pointer}figure[hidden]{display:none}
img{width:100%%;height:180px;object-fit:contain;background:#000}
figcaption small{display:block;color:#888}
figure.fav{outline:3px solid #fb3}figure.fav figcaption::before{content:"\\2605 ";color:#fb3}
</style>
<header>%s<br><input id="cmd" readonly placeholder="Click artworks to pick your favorites">
<button id="copy">Copy command</button> <span id="n"></span></header><main>
%s
</main><script>
const saved=%s;
// unsaved clicks are kept only while favorites.csv stays as it was when they were made
const kept=JSON.parse(localStorage.getItem('favorites')||'{}'), base=saved.join(' ');
const picked=new Set(kept.base===base?kept.ids:saved);
const figures=[...document.querySelectorAll('figure')], known=new Set(figures.map(f=>f.dataset.id));
function draw(){figures.forEach(f=>f.classList.toggle('fav',picked.has(f.dataset.id)));
const ids=[...picked].filter(i=>known.has(i));
cmd.value=ids.length?'python3 scripts/favorites.py '+ids.join(' '):'';n.textContent=ids.length+' picked';
localStorage.setItem('favorites',JSON.stringify({base,ids}))}
document.addEventListener('click',e=>{const f=e.target.closest('figure');
if(f){picked.has(f.dataset.id)?picked.delete(f.dataset.id):picked.add(f.dataset.id);draw()}
const w=e.target.dataset.f;if(w)figures.forEach(g=>g.hidden=w==='picked'?!picked.has(g.dataset.id):
w!=='all'&&!g.dataset.feeds.split(' ').includes(w))});
copy.onclick=()=>navigator.clipboard.writeText(cmd.value);draw();
</script>"""


def main():
    works = all_works()
    if sys.argv[1:]:
        return save(works, sys.argv[1:])
    current = set()
    if (ROOT / "favorites.csv").exists():
        current = {r["url"] for r in read(ROOT / "favorites.csv")}
    cards = "\n".join(
        f'<figure data-id="{html.escape(k)}" data-feeds="{" ".join(w["feeds"])}">'
        f'<img loading="lazy" src="{html.escape(thumb(w["url"]) if not k.startswith("wallside:") else w["url"])}">'
        f'<figcaption>{html.escape(w["caption"])}<small>{", ".join(w["feeds"])}</small></figcaption></figure>'
        for k, w in works.items())
    feeds = sorted({f for w in works.values() for f in w["feeds"]})
    buttons = "".join(f'<button data-f="{f}">{f}</button>' for f in ["all", "picked", *feeds])
    saved = "[" + ",".join(f'"{k}"' for k, w in works.items() if w["url"] in current) + "]"
    out = ROOT / "favorites.html"
    out.write_text(PAGE % (buttons, cards, saved), encoding="utf-8")
    print(f"{len(works)} works: {out}")
    webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
