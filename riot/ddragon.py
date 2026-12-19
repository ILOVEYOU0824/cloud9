"""Download champion names, titles and tags from Riot's Data Dragon (no API key needed).

Writes cache/champions.json: {champion_id: {"key", "en", "ko", "tags"}}.

Usage: python -m riot.ddragon
"""
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "cache" / "champions.json"
CDN = "https://ddragon.leagueoflegends.com"


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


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


if __name__ == "__main__":
    main()
