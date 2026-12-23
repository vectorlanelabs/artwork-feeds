#!/usr/bin/env python3
"""Select works from .cache/candidates.json and write the feed CSVs.

Every chosen image is probed (with the same User-Agent Aerial Views sends) to
confirm it is a JPEG of acceptable size. Works listed in scripts/exclude.txt
(from visual review) are never used.
"""
import concurrent.futures as cf
import csv
import io
import json
import pathlib
import re
import sys
import threading
import time
import unicodedata
import urllib.request

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
APP_UA = "okhttp/5.5.1"  # Aerial Views loads images with OkHttp's default agent
TARGETS = {"japanese": 100, "winter": 100, "impressionism": 200, "landscapes": 200, "masterpieces": 200,
           "seascapes": 150, "rijksmuseum": 200}
MIN_LONG_SIDE = 2000  # pixels actually served (AIC caps public downloads at 1686)
MAX_BYTES = 15_000_000
Image.MAX_IMAGE_PIXELS = None


def plain(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def words(s):
    return [w.strip() for w in s.split("|")]


IMPRESSIONISTS = {  # artist -> most works taken
    "claude monet": 45, "camille pissarro": 30, "alfred sisley": 28, "pierre-auguste renoir": 22,
    "auguste renoir": 22, "berthe morisot": 14, "edgar degas": 12, "mary cassatt": 8,
    "gustave caillebotte": 10, "frederic bazille": 6, "armand guillaumin": 12, "eugene boudin": 24,
    "johan barthold jongkind": 8, "edouard manet": 8, "childe hassam": 22, "john henry twachtman": 14,
    "j. alden weir": 8, "julian alden weir": 8, "theodore robinson": 14, "willard leroy metcalf": 8,
    "william merritt chase": 12, "maximilien luce": 6, "max liebermann": 5, "lilla cabot perry": 5,
    "john leslie breck": 5, "edward henry potthast": 6, "maurice brazil prendergast": 6,
}
LANDSCAPE_MASTERS = words(
    "ruisdael|hobbema|claude lorrain|poussin|constable|turner|corot|thomas cole|frederic edwin church|"
    "bierstadt|kensett|inness|cropsey|durand|canaletto|bellotto|guardi|cuyp|gifford|heade|daubigny|"
    "theodore rousseau|dupre|friedrich|salvator rosa|vernet|hubert robert|moran|doughty|van goyen|"
    "gainsborough|richard wilson|courbet|harpignies|diaz|troyon|koekkoek|achenbach|dahl|homer|"
    "patinir|brueghel|bruegel|salomon van ruysdael|wynants|both|berchem|pynacker|panini|valenciennes")
MASTERS = {  # artist fragment -> fame weight
    **{a: 5 for a in words(
        "vincent van gogh|claude monet|rembrandt|vermeer|leonardo|raphael|titian|el greco|velazquez|"
        "goya|turner|cezanne|seurat|paul gauguin|botticelli|caravaggio|rubens|bruegel|brueghel")},
    **{a: 4 for a in words(
        "edouard manet|renoir|edgar degas|delacroix|courbet|constable|poussin|claude lorrain|hokusai|"
        "winslow homer|john singer sargent|whistler|jacques louis david|jacques-louis david|ingres|"
        "canaletto|tintoretto|veronese|van dyck|frans hals|holbein|cranach|bosch|van eyck|giorgione|"
        "bellini|toulouse-lautrec|henri rousseau|klimt|friedrich|thomas cole|frederic edwin church|"
        "pissarro|jan steen|watteau|fragonard|boucher|chardin|tiepolo|millet")},
    **{a: 3 for a in words(
        "corot|sisley|morisot|cassatt|caillebotte|signac|bonnard|vuillard|redon|puvis|gericault|"
        "gerome|daumier|ruisdael|hobbema|cuyp|pieter de hooch|gerard ter borch|guardi|murillo|"
        "zurbaran|ribera|artemisia|guido reni|carracci|giovanni paolo panini|hogarth|reynolds|"
        "gainsborough|george stubbs|bierstadt|thomas eakins|george bellows|childe hassam|"
        "albert pinkham ryder|george caleb bingham|martin johnson heade|john frederick kensett|"
        "munch|hodler|mondrian|kandinsky|franz marc|emanuel leutze|rosa bonheur|alma-tadema|"
        "perugino|mantegna|piero|fra angelico|memling|david teniers")},
}
WINTER = re.compile(r"\b(snow(s|y|fall|storm|scape|bound)?|winter('s)?|frost(y)?|blizzard|"
                    r"skat(e|ing|ers?)|sleigh(ing|s)?|sledg(e|es|ing)|thaw|ice floes?|frozen)\b", re.I)
SCENE = re.compile(r"\b(landscape|view|river|valley|mountains?|mount|lake|coast|shore|sea(scape)?|forest|"
                   r"woods?|wooded|meadow|pasture|fields?|hills?|park|garden|harbou?r|bay|falls|waterfall|"
                   r"stream|brook|road|bridge|sunset|sunrise|evening|morning|storm|village|mill|castle|"
                   r"ruins|canal|lagoon|venice|rome|beach|cliffs?|marsh|pond|autumn|summer|spring)\b", re.I)
NOT_SCENE = re.compile(r"\b(portrait|madonna|virgin|saint|st\.|christ|study|sketch|still life|head of|"
                       r"self|mrs\.?|mr\.|miss|madame|monsieur|lady|family|nude|bather)\b", re.I)
SEA = re.compile(r"\b(sea(s|scape|coast|shore)?|marine|ocean|coast(al)?|beach|surf|waves?|harbou?r|"
                 r"ships?|boats?|sail(s|ing|boats?)?|shipwreck|fishing|lighthouse|cliffs?|tide|bay|regatta|jetty)\b", re.I)
NOT_SEA = re.compile(r"\b(still life|portrait|river|pond|lake|canal|bathers?|nude)\b", re.I)
NOT_DISPLAY = re.compile(r"\b(fragment|verso|album|leaf from|fan|manuscript|frontispiece|title page|"
                         r"sketchbook|study for|sketch for|copy after|from flowers and grasses|calligraphy)\b", re.I)

# Christian religious art is excluded from every feed (owner's preference). This also
# drops Old Testament scenes. Churches in a landscape or town view are not religious art.
RELIGIOUS_TITLE = re.compile(
    r"\b(christ(?!mas)\w*|jesus|madonna|virgin(?!ia)|saints?|st\.? (john|peter|paul|jerome|francis|george|"
    r"anthony|sebastian|catherine|mary|joseph|luke|matthew|mark|michael|christopher|augustine|margaret)|"
    r"holy|sacred|nativity|annunciation|adoration|magi|shepherds? and|crucifi\w+|calvary|resurrection|"
    r"ascension|assumption|lamentation|entombment|deposition|piet[aà]|last supper|last judg\w+|baptism|"
    r"flight (into|to) egypt|angels?|apostles?|prophet|gospel|bible|biblical|martyr\w*|penitent|magdalen\w*|"
    r"salome|judith|david and|bathsheba|susann?ah?|moses|noah|abraham|isaac|jacob|joseph and|tobias|"
    r"samson|delilah|solomon and|esther|hagar|ruth and|lot and|adam|eve\b|eden|deluge|prodigal|samaritan|"
    r"lazarus|pilgrims? to|procession|monks?|nuns?|hermit|cardinal|pope|bishop|altarpiece|triptych|"
    r"temptation|expulsion|pilate|monastery|friar|our lady|the church|voyage of life|paradise|ecce homo|mater dolorosa|salvator mundi)\b", re.I)
RELIGIOUS_TAG = re.compile(
    r"^(saints?|life of christ|old testament|new testament|religious|religion|christianity|"
    r"madonna and child|life of the virgin mary|angels?|christ( child)?|jesus( christ)?|virgin( mary)?|"
    r"bible|biblical.*|crucifixion|annunciation|nativity|adoration.*|baptism.*)$")


def is_religious(c):
    return bool(RELIGIOUS_TITLE.search(c["title"])
                or any(RELIGIOUS_TAG.match(t) for t in c["tags"])
                or "medieval" in " ".join(c["tags"]))


def is_japanese(c):
    return "japan" in plain(c["nationality"])


def artist_value(c, table, default=0):
    a = plain(c["artist"])
    return next((v for k, v in table.items() if k in a), default)


def is_impressionist(c):
    return (c["kind"] == "painting" and plain(c["artist"]) in IMPRESSIONISTS
            and 1855 <= (c["year"] or 0) <= 1927)


def fit(c):
    """How well the shape fills a 16:9 screen, 0..1."""
    return max(0.0, 1 - abs(c["aspect"] - 1.6) / 1.2) if c["aspect"] else 0.3


def score(c, collection):
    s = 3 * c["highlight"] + 2 * fit(c)
    if c["w"]:
        s += min(max(c["w"], c["h"]), 4000) / 4000
    if c["source"] == "aic":
        s -= 0.5  # lower served resolution
    if collection == "japanese":
        a = plain(c["artist"])
        s += 2 * ("hiroshige" in a or "hokusai" in a or "hasui" in a) + 2 * (c["kind"] == "painting")
    elif collection == "winter":
        s += 2 * bool(WINTER.search(c["title"])) + artist_value(c, MASTERS) / 3
    elif collection == "landscapes":
        s += 3 * any(m in plain(c["artist"]) for m in LANDSCAPE_MASTERS)
    elif collection == "seascapes":
        s += 2 * bool(SEA.search(c["title"])) + artist_value(c, MASTERS) / 3
    elif collection == "rijksmuseum":
        s += artist_value(c, MASTERS) + 2 * bool(SEA.search(c["title"]) or WINTER.search(c["title"]))
    elif collection == "masterpieces":
        s += 2 * artist_value(c, MASTERS)
    else:
        s += artist_value(c, MASTERS) / 3
    return s


def eligible(c, collection):
    year, tags, title = c["year"] or 0, " ".join(c["tags"]), c["title"]
    if is_religious(c) or NOT_DISPLAY.search(title) or not c["artist"] and not is_japanese(c):
        return False
    if c["aspect"] and not 1.15 <= c["aspect"] <= 2.7:
        return False
    if c["source"] == "cleveland" and max(c["w"], c["h"]) < MIN_LONG_SIDE:
        return False
    if c["source"] == "nga" and max(c["w"], c["h"]) < MIN_LONG_SIDE:
        return False
    if c["source"] == "aic" and max(c["w"], c["h"]) < 3000:
        return False
    if collection == "rijksmuseum":
        # its own feed: anything that would suit the landscape, sea, winter or masters feeds
        return (c["source"] == "rijksmuseum" and 1500 <= year <= 1930
                and not re.search(r"still[ -]life|\bnude", f"{title} {tags}", re.I)
                and bool(artist_value(c, MASTERS) >= 3 or SEA.search(title) or WINTER.search(title)
                         or SCENE.search(title) and not NOT_SCENE.search(title)))
    if collection == "japanese":
        return is_japanese(c) and year <= 1955
    if collection == "winter":
        snowy = WINTER.search(title) or re.search(r"\b(snow|winter)\b", tags)
        return c["kind"] == "painting" and bool(snowy) and not re.search(r"\bportrait\b", title, re.I)
    if collection == "seascapes":
        marine = SEA.search(title) or re.search(r"\b(marine|seascape)\b", tags)
        return (c["kind"] == "painting" and bool(marine) and not NOT_SEA.search(title)
                and "still life" not in tags and year <= 1930)
    if c["kind"] != "painting" or is_japanese(c):
        return False
    if collection == "impressionism":
        return is_impressionist(c)
    if collection == "landscapes":
        if not 1500 <= year <= 1900 or plain(c["artist"]) in IMPRESSIONISTS and "boudin" not in plain(c["artist"]):
            return False
        if re.search(r"\b(china|chinese|korea|india|persia|iran|tibet)", plain(c["nationality"])):
            return False
        if NOT_SCENE.search(title):
            return False
        return bool(re.search(r"landscape|seascape|marine", tags) or SCENE.search(title))
    return artist_value(c, MASTERS) >= 3 and year <= 1927


def artist_cap(c, collection):
    a = plain(c["artist"])
    if collection == "japanese":
        return 35 if "hiroshige" in a else 30 if "hokusai" in a else 14 if "hasui" in a else 6
    if collection == "impressionism":
        return IMPRESSIONISTS.get(a, 5)
    if collection == "winter":
        return 8
    if collection == "landscapes":
        return 7
    if collection == "seascapes":
        return 12
    if collection == "rijksmuseum":
        return 8
    return {5: 7, 4: 5, 3: 3}.get(artist_value(c, MASTERS), 2)


def surname(artist):
    parts = re.sub(r"[^a-z ]", " ", plain(artist)).split()
    return parts[-1] if parts else ""


def work_key(c):
    title = re.sub(r"\b(the|a|an|at|of|in|on)\b", " ", plain(re.split(r",? from the series|, from ", c["title"])[0]))
    title = re.sub(r"[^a-z0-9]", "", title)
    if is_japanese(c):
        # one impression per print design, whichever museum holds it
        return (surname(c["artist"]), title, c["year"] if c["kind"] == "painting" else None)
    return (surname(c["artist"]), title, c["year"])


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip(" .;,")


def caption(c):
    title = clean(c["title"])
    title = re.split(r",? from (the|an untitled) series", title)[0]
    who = clean(c["artist"]) or "Unknown artist"
    when = clean(c["date"])
    return f"{title} — {who}" + (f", {when}" if when else "")


# ------------------------------------------------------------------ image probing
PROBES = CACHE / "probes.json"
probes = json.loads(PROBES.read_text()) if PROBES.exists() else {}
aic_lock = threading.Lock()


def probe(url):
    if url in probes:
        return probes[url]
    if "artic.edu" in url:
        with aic_lock:
            time.sleep(1.0)
    result = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": APP_UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                ctype = r.headers.get("Content-Type", "")
                size = int(r.headers.get("Content-Length") or 0)
                head, dims = b"", None
                while dims is None and len(head) < 4_000_000:
                    chunk = r.read(131072)
                    if not chunk:
                        break
                    head += chunk
                    try:
                        dims = Image.open(io.BytesIO(head)).size
                    except Exception:
                        pass
            if ctype.startswith("image/") and dims:
                result = {"w": dims[0], "h": dims[1], "bytes": size, "type": ctype}
            break
        except Exception as e:
            if getattr(e, "code", None) in (400, 404):
                break
            time.sleep(3 * (attempt + 1))
    if result:
        probes[url] = result
    return result


def good_image(p):
    return (p and max(p["w"], p["h"]) >= (1600 if p["w"] == 1686 else MIN_LONG_SIDE)
            and 1.15 <= p["w"] / p["h"] <= 2.7 and p["bytes"] <= MAX_BYTES)


def select(cands, collection, excluded):
    pool = [c for c in cands if eligible(c, collection)
            and not excluded & {f"{c['source']}:{c['id']}", f"{collection}/{c['source']}:{c['id']}"}]
    pool.sort(key=lambda c: (-score(c, collection), c["source"], c["id"]))
    chosen, keys, per_artist = [], set(), {}
    target = TARGETS[collection]
    with cf.ThreadPoolExecutor(6) as ex:
        i = 0
        while i < len(pool) and len(chosen) < target:
            batch = []
            while i < len(pool) and len(batch) < 24:
                c = pool[i]
                i += 1
                who = plain(c["artist"])
                if work_key(c) in keys or per_artist.get(who, 0) >= artist_cap(c, collection):
                    continue
                batch.append(c)
            for c, p in zip(batch, ex.map(probe, [c["url"] for c in batch])):
                who, key = plain(c["artist"]), work_key(c)
                if (len(chosen) >= target or key in keys or not good_image(p)
                        or per_artist.get(who, 0) >= artist_cap(c, collection)):
                    continue
                keys.add(key)
                per_artist[who] = per_artist.get(who, 0) + 1
                chosen.append({**c, "w": p["w"], "h": p["h"], "bytes": p["bytes"]})
            PROBES.write_text(json.dumps(probes))
    print(f"{collection}: {len(chosen)} of {target} (from {len(pool)} eligible)", flush=True)
    return chosen


def write_feed(name, works):
    with open(ROOT / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
        f.write("url,description\n")
        for c in works:
            # Art Institute URLs need a literal comma, so quote them (Aerial Views 1.8.6+)
            url = f'"{c["url"]}"' if "," in c["url"] else c["url"]
            f.write(f'{url},"{caption(c).replace(chr(34), chr(34) * 2)}"\n')


def add_feed(name, cands, excluded):
    """Build one feed and append it to the catalog and mixed.csv, leaving other feeds as they are."""
    catalog = ROOT / "data" / "catalog.csv"
    with open(catalog, encoding="utf-8", newline="") as f:
        header, *rows = [r for r in csv.reader(f)]
    rows = [r for r in rows if r[0] != name]
    works = select(cands, name, excluded)
    write_feed(name, works)
    seen = {r[5] for r in rows} | {r[1] for r in rows}
    with open(ROOT / "mixed.csv", "a", encoding="utf-8", newline="") as f:
        for c in works:
            if c["url"] not in seen and caption(c) not in seen:
                url = f'"{c["url"]}"' if "," in c["url"] else c["url"]
                f.write(f'{url},"{caption(c).replace(chr(34), chr(34) * 2)}"\n')
    rows += [[name, caption(c), c["source"], c["id"], c["page"], c["url"], c["w"], c["h"],
              "CC0 / public domain"] for c in works]
    with open(catalog, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([header, *rows])


def main():
    cands = json.loads((CACHE / "candidates.json").read_text())
    ex_file = ROOT / "scripts" / "exclude.txt"
    excluded = set()
    if ex_file.exists():
        excluded = {ln.split("#")[0].strip() for ln in ex_file.read_text().splitlines()} - {""}
    if sys.argv[1:]:
        for name in sys.argv[1:]:
            add_feed(name, cands, excluded)
        return
    feeds = {name: select(cands, name, excluded) for name in TARGETS}

    mixed, keys, urls = [], set(), set()
    for works in feeds.values():
        for c in works:
            if work_key(c) not in keys and c["url"] not in urls:
                keys.add(work_key(c))
                urls.add(c["url"])
                mixed.append(c)
    mixed.sort(key=lambda c: (c["url"].rsplit("/", 3)[-2:], c["url"]))  # stable, museum-agnostic order
    feeds["mixed"] = mixed
    print("mixed:", len(mixed))

    (ROOT / "data").mkdir(exist_ok=True)
    with open(ROOT / "data" / "catalog.csv", "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["feed", "caption", "source", "object_id", "museum_page", "image_url",
                      "width", "height", "license"])
        for name, works in feeds.items():
            write_feed(name, works)
            if name != "mixed":
                for c in works:
                    out.writerow([name, caption(c), c["source"], c["id"], c["page"], c["url"],
                                  c["w"], c["h"], "CC0 / public domain"])
    (CACHE / "feeds.json").write_text(json.dumps(feeds))


if __name__ == "__main__":
    main()
