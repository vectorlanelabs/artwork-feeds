#!/usr/bin/env python3
"""Collect public-domain artwork candidates from open-access museum sources.

Writes .cache/candidates.json. Every record comes straight from museum metadata;
nothing is invented. Re-runs reuse cached responses.

    python3 scripts/fetch.py               # every source
    python3 scripts/fetch.py rijksmuseum   # refresh one source, keep the rest
"""
import concurrent.futures as cf
import csv
import hashlib
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
UA = "artwork-feeds/1.0 (+https://github.com/vectorlanelabs/artwork-feeds)"
csv.field_size_limit(10**9)


blocked_hosts = set()  # hosts that answered 403: stop asking them


def fetch(url, path, tries=5):
    if path.exists():
        return path.read_bytes()
    host = urllib.parse.urlsplit(url).hostname
    if host in blocked_hosts:
        return None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "AIC-User-Agent": UA})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = r.read()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 403:
                print(f"  {host} refused (403); using only cached responses from it", flush=True)
                blocked_hosts.add(host)
                return None
            time.sleep(5 * (attempt + 1))
        except Exception:
            time.sleep(5 * (attempt + 1))
    print("  gave up:", url)
    return None


def get_json(url):
    data = fetch(url, CACHE / "http" / (hashlib.sha1(url.encode()).hexdigest() + ".json"))
    return json.loads(data) if data else None


def record(**kw):
    base = dict(source="", id="", title="", artist="", date="", year=None, nationality="",
                kind="painting", url="", page="", w=0, h=0, aspect=0, highlight=False, tags=[])
    base.update(kw)
    return base


# ---------------------------------------------------------------- National Gallery of Art
def nga():
    base = "https://raw.githubusercontent.com/NationalGalleryOfArt/opendata/main/data/"

    def rows(name):
        fetch(base + name + ".csv", CACHE / "nga" / (name + ".csv"))
        return csv.DictReader(open(CACHE / "nga" / (name + ".csv"), encoding="utf-8-sig"))

    objs = {r["objectid"]: r for r in rows("objects") if r["classification"] == "Painting"}
    people = {r["constituentid"]: r for r in rows("constituents")}
    artist = {}
    for r in rows("objects_constituents"):
        if r["objectid"] in objs and r["roletype"] == "artist":
            prev = artist.get(r["objectid"])
            if prev is None or int(r["displayorder"]) < prev[0]:
                artist[r["objectid"]] = (int(r["displayorder"]), people.get(r["constituentid"], {}))
    terms = {}
    for r in rows("objects_terms"):
        if r["objectid"] in objs and r["termtype"] in ("Theme", "Style", "Keyword", "School"):
            terms.setdefault(r["objectid"], []).append(r["term"].lower())
    out = []
    for r in rows("published_images"):
        o = objs.get(r["depictstmsobjectid"])
        if not o or r["openaccess"] != "1" or r["viewtype"] != "primary":
            continue
        who = artist.get(o["objectid"], (0, {}))[1]
        w, h = int(r["width"]), int(r["height"])
        out.append(record(
            source="nga", id=o["objectid"], title=o["title"],
            artist=who.get("forwarddisplayname") or o["attribution"],
            date=o["displaydate"], year=int(o["beginyear"]) if o["beginyear"] else None,
            nationality=who.get("nationality", ""),
            url=r["iiifurl"] + "/full/!3840%2C2160/0/default.jpg",
            page=f"https://www.nga.gov/collection/art-object-page.{o['objectid']}.html",
            w=w, h=h, aspect=w / h, tags=terms.get(o["objectid"], [])))
    return out


# ---------------------------------------------------------------- Cleveland Museum of Art
def cleveland():
    out = []
    api = "https://openaccess-api.clevelandart.org/api/artworks/?cc0&has_image=1&limit=1000&"
    for query in ("type=Painting", "type=Print&q=Japan"):
        skip = 0
        while True:
            d = get_json(f"{api}{query}&skip={skip}")
            for a in d["data"]:
                img = (a.get("images") or {}).get("print")
                if not img or not img.get("width") or not img.get("height") or a.get("share_license_status") != "CC0":
                    continue
                maker = (a.get("creators") or [{}])[0]
                desc = maker.get("description", "")
                culture = " ".join(a.get("culture") or [])
                w, h = int(img["width"]), int(img["height"])
                out.append(record(
                    source="cleveland", id=str(a["id"]), title=a["title"],
                    artist=desc.split(" (")[0], date=a.get("creation_date") or "",
                    year=a.get("creation_date_earliest"),
                    nationality=desc.partition(" (")[2].split(",")[0].strip(") ") + " " + culture,
                    kind="print" if a["type"] == "Print" else "painting",
                    url=img["url"], page=a["url"], w=w, h=h, aspect=w / h,
                    tags=[(a.get("department") or "").lower()]))
            skip += 1000
            if skip >= d["info"]["total"]:
                break
    return out


# ---------------------------------------------------------------- Art Institute of Chicago
def aic():
    fields = ("id,title,artist_title,date_display,date_start,place_of_origin,image_id,thumbnail,"
              "artwork_type_title,is_public_domain,is_boosted,style_titles,subject_titles")
    queries = [("Painting", q) for q in (
        "", "impressionism", "landscape", "snow", "winter", "Japan", "Monet", "Renoir", "Pissarro",
        "Sisley", "Caillebotte", "Van Gogh", "Cezanne", "Seurat", "Turner", "Constable", "Homer")]
    queries += [("Print", q) for q in ("Hokusai", "Hiroshige", "Hasui", "Japan snow", "Japan landscape")]
    seen, out = set(), []
    for kind, q in queries:
        for page in range(1, 4):
            params = {"limit": 100, "page": page, "fields": fields, "q": q,
                      "query[bool][must][0][term][is_public_domain]": "true",
                      "query[bool][must][1][match][artwork_type_title]": kind}
            d = get_json("https://api.artic.edu/api/v1/artworks/search?" + urllib.parse.urlencode(params))
            time.sleep(1.1)  # documented limit: 60 requests/minute
            if not d or not d.get("data"):
                break
            for a in d["data"]:
                t = a.get("thumbnail") or {}
                if (a["id"] in seen or not a.get("is_public_domain") or not a.get("image_id")
                        or a.get("artwork_type_title") != kind or not t.get("height")):
                    continue
                seen.add(a["id"])
                out.append(record(
                    source="aic", id=str(a["id"]), title=a["title"], artist=a.get("artist_title") or "",
                    date=a.get("date_display") or "", year=a.get("date_start"),
                    nationality=a.get("place_of_origin") or "", kind=kind.lower(),
                    url=f"https://www.artic.edu/iiif/2/{a['image_id']}/full/1686,/0/default.jpg",
                    page=f"https://www.artic.edu/artworks/{a['id']}", w=t["width"], h=t["height"],
                    aspect=t["width"] / t["height"], highlight=bool(a.get("is_boosted")),
                    tags=[s.lower() for s in (a.get("style_titles") or []) + (a.get("subject_titles") or [])]))
    return out


# ---------------------------------------------------------------- Metropolitan Museum of Art
MET = "https://collectionapi.metmuseum.org/public/collection/"


def met_ids(params, cap):
    ids, offset = [], 0
    while offset < cap:
        q = urllib.parse.urlencode({"hasImages": "true", "isPublicDomain": "true",
                                    "limit": 500, "offset": offset, **params})
        d = get_json(MET + "v1.1/search?" + q)
        if not d or not d.get("objectIDs"):
            break
        ids += d["objectIDs"]
        offset += 500
        if offset >= d["total"]:
            break
    return ids


def met():
    queries = [
        ({"departmentId": 11, "q": "painting"}, 3000),
        ({"departmentId": 1, "q": "landscape"}, 500),
        ({"departmentId": 1, "q": "snow"}, 200),
        ({"departmentId": 6, "q": "Japan screen"}, 300),
        ({"departmentId": 6, "q": "Hokusai"}, 250),
        ({"departmentId": 6, "q": "Hiroshige"}, 500),
        ({"departmentId": 6, "q": "Japan snow"}, 250),
        ({"departmentId": 6, "q": "Japanese landscape painting"}, 250),
    ]
    ids = list(dict.fromkeys(i for params, cap in queries for i in met_ids(params, cap)))
    print("  met objects to read:", len(ids), flush=True)

    def one(i):
        cached = (CACHE / "http" / (hashlib.sha1(f"{MET}v1/objects/{i}".encode()).hexdigest() + ".json")).exists()
        d = get_json(f"{MET}v1/objects/{i}")
        if not cached:
            time.sleep(0.4)  # 4 workers -> at most 10 requests/second (limit is 80)
        return d

    out = []
    with cf.ThreadPoolExecutor(4) as pool:
        for a in pool.map(one, ids):
            if not a or not a.get("isPublicDomain") or not a.get("primaryImage"):
                continue
            kind = {"Paintings": "painting", "Prints": "print", "Screens": "painting"}.get(
                a.get("classification", "").split("|")[0].split("-")[0])
            if a.get("objectName", "").lower().startswith("painting"):
                kind = "painting"
            if "screen" in a.get("objectName", "").lower():
                kind = "painting"
            if "print" in a.get("objectName", "").lower():
                kind = "print"
            if not kind:
                continue
            aspect = 0
            for m in a.get("measurements") or []:
                v = m.get("elementMeasurements") or {}
                if m.get("elementName") in ("Overall", "Image", "Sheet", "Unframed") and v.get("Height") and v.get("Width"):
                    aspect = v["Width"] / v["Height"]
                    if m["elementName"] == "Image":
                        break
            out.append(record(
                source="met", id=str(a["objectID"]), title=a["title"], artist=a.get("artistDisplayName", ""),
                date=a.get("objectDate", ""), year=a.get("objectBeginDate"),
                nationality=f"{a.get('artistNationality', '')} {a.get('culture', '')} {a.get('country', '')}",
                kind=kind, url=a["primaryImage"].replace(" ", "%20"), page=a["objectURL"], aspect=aspect,
                highlight=bool(a.get("isHighlight")),
                tags=[t["term"].lower() for t in a.get("tags") or []]))
    return out


# ---------------------------------------------------------------- Rijksmuseum
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
NS = {"rdf": RDF[1:-1], "dc": "http://purl.org/dc/elements/1.1/", "dcterms": "http://purl.org/dc/terms/",
      "edm": "http://www.europeana.eu/schemas/edm/", "skos": "http://www.w3.org/2004/02/skos/core#"}


def rijks_record(xml):
    """One painting's EDM record, or None unless it is public domain with an English title."""
    root = ET.fromstring(xml)

    def english(node, tag):
        return next((e.text for e in node.findall(tag, NS)
                     if e.get("{http://www.w3.org/XML/1998/namespace}lang") == "en"), "")

    def attr(path):
        node = root.find(path, NS)
        return "" if node is None else node.get(RDF + "resource", "")

    work = root.find("edm:ProvidedCHO", NS)
    image = attr(".//edm:isShownBy")
    if work is None or "publicdomain" not in attr(".//edm:rights") or "/full/max/" not in image:
        return None
    title = english(work, "dc:title")
    creator = attr("edm:ProvidedCHO/dc:creator")
    agent = next((a for a in root.findall("edm:Agent", NS) if a.get(RDF + "about") == creator), None)
    artist = ""
    if agent is not None:
        names = [e.text for e in agent.findall("skos:altLabel", NS) if "," not in e.text]
        artist = english(agent, "skos:prefLabel") or (names[0] if names else
                                                      agent.findtext("skos:prefLabel", "", NS))
    date = english(work, "dcterms:created")
    year = re.search(r"\d{4}", date)
    size = re.search(r"height ([\d.]+) cm . width ([\d.]+) cm", english(work, "dcterms:extent"))
    tags = [english(n, "skos:prefLabel").lower() for n in root if n.tag != f"{{{NS['edm']}}}Agent"]
    # Iconclass 11 is Christianity and 7 is the Bible
    if re.search(r'iconclass\.org/(11|7)', xml.decode("utf-8", "replace")):
        tags.append("religious")
    if not title:
        return None
    about = work.get(RDF + "about")
    return record(
        source="rijksmuseum", id=about.rsplit("/", 1)[-1], title=title, artist=artist, date=date,
        year=int(year.group()) if year else None,
        url=image.replace("/full/max/", "/full/%213840%2C3840/"), page=attr(".//edm:isShownAt"),
        aspect=float(size[2]) / float(size[1]) if size and float(size[1]) else 0, tags=[t for t in tags if t])


def rijksmuseum():
    url = "https://data.rijksmuseum.nl/search/collection?type=painting&imageAvailable=true"
    ids = []
    while url:
        d = get_json(url)
        if not d:
            break
        ids += [i["id"].rsplit("/", 1)[-1] for i in d["orderedItems"]]
        url = (d.get("next") or {}).get("id")
    print("  rijksmuseum objects to read:", len(ids), flush=True)

    def one(i):
        url = f"https://data.rijksmuseum.nl/{i}?_profile=edm&_mediatype=application/rdf%2Bxml"
        path = CACHE / "http" / (hashlib.sha1(url.encode()).hexdigest() + ".xml")
        cached = path.exists()
        data = fetch(url, path)
        if not cached:
            time.sleep(0.4)
        return rijks_record(data) if data else None

    with cf.ThreadPoolExecutor(4) as pool:
        return [r for r in pool.map(one, ids) if r]


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True)
    sources = [nga, cleveland, aic, met, rijksmuseum]
    everything = []
    if sys.argv[1:]:
        sources = [s for s in sources if s.__name__ in sys.argv[1:]]
        kept = json.loads((CACHE / "candidates.json").read_text())
        everything = [c for c in kept if c["source"] not in sys.argv[1:]]
    for source in sources:
        found = source()
        print(f"{source.__name__}: {len(found)} candidates", flush=True)
        everything += found
    (CACHE / "candidates.json").write_text(json.dumps(everything))
