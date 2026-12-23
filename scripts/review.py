#!/usr/bin/env python3
"""Write review.html, a local thumbnail page for culling works, and open it.

Click the works you don't want, then run the command shown at the top of the page.
"""
import csv
import html
import pathlib
import webbrowser

ROOT = pathlib.Path(__file__).resolve().parent.parent


def thumb(url):
    return (url.replace("!3840%2C2160", "!400,400").replace("%213840%2C3840", "%21400%2C400").replace("_print.jpg", "_web.jpg")
            .replace("/CRDImages/ep/original/", "/CRDImages/ep/web-large/")
            .replace("/original/", "/web-large/").replace("/full/1686,/", "/full/400,/"))


def main():
    works = {}
    for r in csv.DictReader(open(ROOT / "data" / "catalog.csv", encoding="utf-8")):
        key = f"{r['source']}:{r['object_id']}"
        works.setdefault(key, {**r, "feeds": []})["feeds"].append(r["feed"])
    cards = "\n".join(
        f'<figure data-id="{k}" data-feeds="{" ".join(w["feeds"])}">'
        f'<img loading="lazy" src="{html.escape(thumb(w["image_url"]))}">'
        f'<figcaption>{html.escape(w["caption"])}<small>{", ".join(w["feeds"])}</small></figcaption></figure>'
        for k, w in works.items())
    feeds = sorted({f for w in works.values() for f in w["feeds"]})
    buttons = "".join(f'<button data-f="{f}">{f}</button>' for f in ["all", *feeds])
    page = """<!doctype html><meta charset="utf-8"><title>Cull artwork</title>
<style>
body{font:14px system-ui;background:#111;color:#ddd;margin:0;padding:0 16px}
header{position:sticky;top:0;background:#111;padding:12px 0;z-index:1}
input{width:60%%;font:13px monospace;padding:6px}button{margin:0 4px 6px 0;padding:4px 10px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
figure{margin:0;cursor:pointer}img{width:100%%;height:180px;object-fit:contain;background:#000}
figcaption small{display:block;color:#888}figure.out{outline:3px solid #e44}figure.out img{opacity:.25}
</style>
<header>%s<br><input id="cmd" readonly placeholder="Click artworks to mark them for removal">
<button id="copy">Copy command</button> <span id="n"></span></header><main>
%s
</main><script>
const marked=new Set(JSON.parse(localStorage.getItem('cull')||'[]'));
function draw(){document.querySelectorAll('figure').forEach(f=>f.classList.toggle('out',marked.has(f.dataset.id)));
const ids=[...marked].filter(i=>document.querySelector(`[data-id="${i}"]`));
cmd.value=ids.length?'python3 scripts/cull.py '+ids.join(' '):'';n.textContent=ids.length+' marked';
localStorage.setItem('cull',JSON.stringify(ids))}
document.addEventListener('click',e=>{const f=e.target.closest('figure');
if(f){marked.has(f.dataset.id)?marked.delete(f.dataset.id):marked.add(f.dataset.id);draw()}
if(e.target.dataset.f){const w=e.target.dataset.f;document.querySelectorAll('figure').forEach(g=>
g.hidden=w!=='all'&&!g.dataset.feeds.split(' ').includes(w))}});
copy.onclick=()=>navigator.clipboard.writeText(cmd.value);draw();
</script>""" % (buttons, cards)
    out = ROOT / "review.html"
    out.write_text(page, encoding="utf-8")
    print(f"{len(works)} works: {out}")
    webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
