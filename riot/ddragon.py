"""Download champion names, titles, tags and skills from Riot's Data Dragon (no API key needed).

Writes cache/champions.json: {champion_id: {"key", "en", "ko", "tags"}}
and cache/skills.json: every champion's passive, Q/W/E/R, cooldowns and Riot's tips.

Usage: python -m riot.ddragon
"""
import json
import pathlib
import re
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "cache" / "champions.json"
SKILLS = ROOT / "cache" / "skills.json"
ITEMS = ROOT / "cache" / "items.json"
CDN = "https://ddragon.leagueoflegends.com"


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


IMG = ROOT / "cache" / "img"


def champion_image(version, key, art=False):
    """A champion's square icon (PNG), or its wide art (JPEG) with art=True, kept on disk so the dashboard works
    without internet at a venue. None for a bad name or when it is not on disk and Data Dragon cannot be reached."""
    if not re.fullmatch(r"[A-Za-z0-9]+", key) or not re.fullmatch(r"[0-9.]+", version):
        return None
    path = IMG / version / (f"{key}.jpg" if art else f"{key}.png")
    # Data Dragon spells this one champion's art differently from its key.
    url = f"{CDN}/cdn/img/champion/centered/{'FiddleSticks' if key == 'Fiddlesticks' else key}_0.jpg" if art \
        else f"{CDN}/cdn/{version}/img/champion/{key}.png"
    if not path.exists():
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                data = r.read()
        except OSError:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path.read_bytes()


def main():
    version = fetch(f"{CDN}/api/versions.json")[0]
    en = fetch(f"{CDN}/cdn/{version}/data/en_US/champion.json")["data"]
    ko = fetch(f"{CDN}/cdn/{version}/data/ko_KR/champion.json")["data"]
    champs = {int(c["key"]): {"key": k, "en": c["name"], "ko": ko[k]["name"], "tags": c["tags"]}
              for k, c in en.items()}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"version": version, "champions": champs}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"Data Dragon {version}: {len(champs)} champions -> {OUT}")
    skills(version)
    items(version)
    missing = [c["key"] for c in champs.values() if champion_image(version, c["key"]) is None]
    print(f"Champion icons -> {IMG / version}" + (f" (failed: {', '.join(missing)})" if missing else ""))


def clean(text):
    """Data Dragon descriptions carry HTML-ish tags and {{ }} placeholders."""
    text = re.sub(r"<br\s*/?>", " ", text or "")
    text = re.sub(r"<[^>]+>|\{\{[^}]*\}\}", "", text)
    return re.sub(r"\s+", " ", text).strip()


def skills(version):
    """Every champion's passive and Q/W/E/R (Korean text and names, English text for classification and the
    English dashboard), cooldowns, ranges and Riot's own play/counter tips in both languages -> cache/skills.json."""
    full = {loc: fetch(f"{CDN}/cdn/{version}/data/{loc}/championFull.json")["data"] for loc in ("ko_KR", "en_US")}
    out = {}
    for key, ko in full["ko_KR"].items():
        en = full["en_US"][key]
        spells = [{"slot": slot, "name": s["name"], "name_en": e["name"], "desc": clean(s["description"]),
                   "en": clean(e["description"]), "cd": s["cooldown"], "range": s["range"]}
                  for slot, s, e in zip("QWER", ko["spells"], en["spells"])]
        out[key] = {"passive": {"name": ko["passive"]["name"], "name_en": en["passive"]["name"],
                                "desc": clean(ko["passive"]["description"]), "en": clean(en["passive"]["description"])},
                    "spells": spells, "allytips": [clean(t) for t in ko["allytips"]],
                    "enemytips": [clean(t) for t in ko["enemytips"]],
                    "allytips_en": [clean(t) for t in en["allytips"]],
                    "enemytips_en": [clean(t) for t in en["enemytips"]], "info": ko["info"]}
    SKILLS.write_text(json.dumps({"version": version, "champions": out}, ensure_ascii=False), encoding="utf-8")
    print(f"{len(out)} champions' skills and tips -> {SKILLS}")


def items(version):
    """Summoner's Rift items in both languages: price, what they build from and into, Riot's tags -> cache/items.json.
    riot.builds uses it to tell finished items from components."""
    ko = fetch(f"{CDN}/cdn/{version}/data/ko_KR/item.json")["data"]
    en = fetch(f"{CDN}/cdn/{version}/data/en_US/item.json")["data"]
    out = {i: {"ko": ko[i]["name"], "en": e["name"], "gold": e["gold"]["total"], "from": e.get("from", []),
               "into": e.get("into", []), "tags": e.get("tags", []), "depth": e.get("depth", 1)}
           for i, e in en.items() if i in ko and e.get("maps", {}).get("11") and e["gold"].get("purchasable")}
    ITEMS.write_text(json.dumps({"version": version, "items": out}, ensure_ascii=False), encoding="utf-8")
    print(f"{len(out)} items -> {ITEMS}")


if __name__ == "__main__":
    main()
