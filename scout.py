"""MasturNation felderítő: kis magyar előadókat gyűjt több helyről.

Források:
  MusicBrainz  kulcs nélkül is megy (ez mindig fut)
  Spotify      ha van SPOTIFY_CLIENT_ID és SPOTIFY_CLIENT_SECRET
  Last.fm      ha van LASTFM_API_KEY

Naponta egyszer fut (GitHub Actions). Az új találatok a new_leads.md fájlba
kerülnek, az összes eddigi a leads.csv-be, a seen.json pedig azt jegyzi, kit
láttunk már, hogy ne ismétlődjön.
"""
import base64, csv, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import date

CID = os.environ.get("SPOTIFY_CLIENT_ID")
SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET")
LASTFM = os.environ.get("LASTFM_API_KEY")
UA = "MasturNationScout/1.0 (masturnation.management@gmail.com)"
YEAR = date.today().year

# Ezeket nyugodtan átírhatod
MAX_FOLLOWERS = 3000     # Spotify: ennél nagyobb már nem "kicsi"
MIN_FOLLOWERS = 10
MAX_POPULARITY = 30      # Spotify népszerűség 0-100
MAX_LASTFM_LISTENERS = 20000
MB_SINCE = YEAR - 4      # MusicBrainz: ennél régebben indult előadók kimaradnak
MB_TAGS = ["hip hop", "rap", "trap", "pop", "rock", "indie", "punk", "electronic", "drill"]
SP_GENRES = ["hungarian hip hop", "hungarian trap", "hungarian pop", "hungarian rock",
             "hungarian indie", "hungarian punk", "hungarian electronic", "magyar hip hop"]
SP_TRACKS = ["rap", "trap", "drill", "indie", "punk", "pop", "freestyle", "magyar",
             "budapest", "csepel", "underground"]
LF_TAGS = ["hungarian hip-hop", "hungarian rap", "hungarian trap", "hungarian indie",
           "hungarian pop", "hungarian punk", "magyar"]

def req(url, data=None, headers=None):
    h = {"User-Agent": UA}; h.update(headers or {})
    r = urllib.request.Request(url, data=data, headers=h)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(r, timeout=30) as f:
                return json.load(f)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                time.sleep(int(e.headers.get("Retry-After", "5")) + 1); continue
            print("Hiba", e.code, url.split("?")[0], file=sys.stderr); return None
        except Exception as e:
            print("Hiba", e, file=sys.stderr); time.sleep(2)
    return None

leads = {}   # kulcs -> találat
def add(key, name, source, link, info, genre="nincs megadva"):
    leads.setdefault(key, {"nev": name, "forras": source, "info": info,
                           "mufaj": genre, "link": link})

# ---------- MusicBrainz (kulcs nélkül, max. 1 kérés/mp)
def musicbrainz():
    base = "https://musicbrainz.org/ws/2/artist"
    for tag in MB_TAGS:
        q = f'area:Hungary AND begin:[{MB_SINCE} TO *] AND tag:"{tag}"'
        d = req(base + "?" + urllib.parse.urlencode({"query": q, "fmt": "json", "limit": 100}))
        time.sleep(1.1)
        for a in (d or {}).get("artists", []):
            if a.get("life-span", {}).get("ended"): continue
            tags = [t["name"] for t in sorted(a.get("tags", []), key=lambda t: -t.get("count", 0))][:3]
            add("mb:" + a["id"], a["name"], "MusicBrainz",
                "https://musicbrainz.org/artist/" + a["id"],
                "indult: " + a.get("life-span", {}).get("begin", "?"),
                ", ".join(tags) or tag)

# ---------- Spotify
def spotify():
    out = req("https://accounts.spotify.com/api/token", data=b"grant_type=client_credentials",
              headers={"Authorization": "Basic " + base64.b64encode(f"{CID}:{SECRET}".encode()).decode(),
                       "Content-Type": "application/x-www-form-urlencoded"})
    if not out:
        print("Spotify: nem sikerült tokent kérni, kihagyom.", file=sys.stderr); return
    hdr = {"Authorization": "Bearer " + out["access_token"]}
    def api(path, **p):
        return req("https://api.spotify.com/v1/" + path + "?" + urllib.parse.urlencode(p), headers=hdr)
    arts = {}
    for g in SP_GENRES:
        for off in range(0, 50, 10):
            d = api("search", q=f'genre:"{g}"', type="artist", market="HU", limit=10, offset=off)
            items = ((d or {}).get("artists") or {}).get("items") or []
            if not items: break
            for a in items: arts[a["id"]] = a
    ids = set()
    for kw in SP_TRACKS:
        for off in range(0, 50, 10):
            d = api("search", q=f"{kw} year:{YEAR}", type="track", market="HU", limit=10, offset=off)
            items = ((d or {}).get("tracks") or {}).get("items") or []
            if not items: break
            for t in items:
                for a in t["artists"]: ids.add(a["id"])
    ids = [i for i in ids if i not in arts]
    for i in range(0, len(ids), 50):
        d = api("artists", ids=",".join(ids[i:i+50]))
        for a in (d or {}).get("artists", []) or []:
            if a: arts[a["id"]] = a
    for a in arts.values():
        fol = (a.get("followers") or {}).get("total", 0)
        if MIN_FOLLOWERS <= fol <= MAX_FOLLOWERS and a.get("popularity", 0) <= MAX_POPULARITY:
            add("sp:" + a["id"], a["name"], "Spotify", a["external_urls"]["spotify"],
                f"{fol} követő", ", ".join(a.get("genres", [])) or "nincs megadva")

# ---------- Last.fm
def lastfm():
    def api(**p):
        p.update(api_key=LASTFM, format="json")
        return req("https://ws.audioscrobbler.com/2.0/?" + urllib.parse.urlencode(p))
    for tag in LF_TAGS:
        for page in (1, 2, 3):
            d = api(method="tag.gettopartists", tag=tag, limit=50, page=page)
            for a in ((d or {}).get("topartists") or {}).get("artist", []):
                info = api(method="artist.getinfo", artist=a["name"])
                st = ((info or {}).get("artist") or {}).get("stats", {})
                lis = int(st.get("listeners", 10**9) or 10**9)
                if 0 < lis <= MAX_LASTFM_LISTENERS:
                    add("lf:" + a["name"].lower(), a["name"], "Last.fm", a["url"],
                        f"{lis} hallgató", tag)
                time.sleep(0.25)

musicbrainz()
if CID and SECRET: spotify()
else: print("Spotify kulcs nincs, kihagyom.")
if LASTFM: lastfm()
else: print("Last.fm kulcs nincs, kihagyom.")

# ---------- szűrés, mentés
seen = json.load(open("seen.json", encoding="utf-8")) if os.path.exists("seen.json") else {}
seen_names = {v.lower() for v in seen.values()}
new = []
for k, l in leads.items():
    if k in seen or l["nev"].lower() in seen_names: continue
    l["datum"] = date.today().isoformat()
    new.append(l); seen[k] = l["nev"]; seen_names.add(l["nev"].lower())

# az oldal ezt az egy fájlt olvassa
allj = json.load(open("leads.json", encoding="utf-8")) if os.path.exists("leads.json") else []
allj = [{k: n[k] for k in ["datum", "nev", "forras", "info", "mufaj", "link"]} for n in new] + allj
json.dump({"frissitve": date.today().isoformat(), "uj": len(new), "leads": allj[:1500]},
          open("leads.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

with open("new_leads.md", "w", encoding="utf-8") as f:
    f.write(f"# Új előadók, {date.today().isoformat()}\n\n")
    if not new: f.write("Ma nem találtam új jelöltet.\n")
    for n in new:
        f.write(f"- **{n['nev']}** ({n['forras']}), {n['info']}, {n['mufaj']}\n  {n['link']}\n")
if new:
    exists = os.path.exists("leads.csv")
    with open("leads.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["datum", "nev", "forras", "info", "mufaj", "link"])
        if not exists: w.writeheader()
        w.writerows([{k: n[k] for k in ["datum", "nev", "forras", "info", "mufaj", "link"]} for n in new])
json.dump(seen, open("seen.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(new)} új jelölt.")
