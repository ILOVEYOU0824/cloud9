"""Team composition profiles: what a draft is built to do (engage, poke, protect, split, ...).

Each champion has a damage type and composition tags; "+" marks a defining strength (weight 2).
The tags are coaching vocabulary, hand-labelled; damage type is replaced by the real share of magic
damage from collected games once a champion has enough of them. Champions not labelled here fall back
to Riot's Data Dragon class tags.
"""
import collections
import json
import sqlite3

from riot.i18n import t
from riot.model import CHAMPS, DB

ARCHETYPES = ("engage", "dive", "poke", "peel", "pick", "split")
KO = {"engage": "돌격", "dive": "진입", "poke": "포킹", "peel": "보호", "pick": "캐치", "split": "스플릿",
      "frontline": "앞라인", "scaling": "후반", "early": "초반"}
COMP_KO = {"engage": "돌격 조합", "dive": "다이브 조합", "poke": "포킹 조합", "peel": "보호 조합",
           "pick": "캐치 조합", "split": "스플릿 조합"}
EN = {"engage": "Engage", "dive": "Dive", "poke": "Poke", "peel": "Peel", "pick": "Pick", "split": "Split",
      "frontline": "Front line", "scaling": "Scaling", "early": "Early game"}
COMP_EN = {"engage": "Engage comp", "dive": "Dive comp", "poke": "Poke comp", "peel": "Protect-the-carry comp",
           "pick": "Pick comp", "split": "Split-push comp"}


def label(a):
    """An archetype or tag name in the response language."""
    return t(KO, EN)[a]


def comp_name(a):
    return t(COMP_KO, COMP_EN).get(a)
MIN_STAT_GAMES = 30

LABELS = """
Aatrox AD frontline dive split | Ahri AP pick+ poke | Akali AP dive split pick | Akshan AD pick split early
Alistar AP engage+ frontline peel | Ambessa AD dive+ split early | Amumu AP engage+ frontline
Anivia AP poke peel scaling | Annie AP engage pick | Aphelios AD scaling+ | Ashe AD pick engage poke
AurelionSol AP scaling+ poke | Aurora AP pick dive | Azir AP scaling+ poke engage | Bard AP pick+ engage
Belveth AD scaling dive | Blitzcrank AP pick+ | Brand AP poke | Braum AP peel+ frontline | Briar AD dive early
Caitlyn AD poke early | Camille AD split+ dive pick | Cassiopeia AP scaling | Chogath AP frontline pick scaling
Corki MIX poke scaling | Darius AD frontline early split | Diana AP engage dive | DrMundo AD frontline+ scaling
Draven AD early+ | Ekko AP dive pick | Elise AP pick early | Evelynn AP pick+ | Ezreal AD poke+
Fiddlesticks AP engage | Fiora AD split+ scaling | Fizz AP dive pick | Galio AP engage frontline peel
Gangplank AD scaling poke | Garen AD frontline | Gnar AD frontline engage | Gragas AP engage pick frontline
Graves AD early | Gwen AP split scaling | Hecarim AD engage+ dive | Heimerdinger AP poke | Hwei AP poke pick
Illaoi AD split frontline | Irelia AD dive split | Ivern AP peel | Janna AP peel+ | JarvanIV AD engage+ early
Jax AD split+ scaling | Jayce AD poke+ early | Jhin AD pick poke | Jinx AD scaling+ | KSante AD frontline+ engage
Kaisa MIX dive scaling | Kalista AD early engage | Karma AP poke peel | Karthus AP scaling | Kassadin AP scaling+ dive
Katarina AP dive | Kayle MIX scaling+ | Kayn AD dive pick | Kennen AP engage+ | Khazix AD pick | Kindred AD scaling
Kled AD engage dive early | KogMaw MIX scaling+ | Leblanc AP pick+ | LeeSin AD pick early | Leona AP engage+ frontline
Lillia AP engage scaling | Lissandra AP engage peel | Lucian AD early+ | Lulu AP peel+ | Lux AP pick poke
Malphite AP engage+ frontline | Malzahar AP pick | Maokai AP engage frontline peel | MasterYi AD scaling
Mel AP poke peel | Milio AP peel+ | MissFortune AD early engage | MonkeyKing AD engage dive
Mordekaiser AP frontline split | Morgana AP pick peel | Naafiri AD pick dive | Nami AP peel engage
Nasus AD split scaling | Nautilus AP engage+ pick frontline | Neeko AP engage pick | Nidalee AP poke early
Nilah AD scaling | Nocturne AD dive pick | Nunu AP engage pick | Olaf AD early dive | Orianna AP engage peel scaling
Ornn AP engage+ frontline+ | Pantheon AD early pick | Poppy AP frontline peel | Pyke AD pick+ | Qiyana AD engage pick
Quinn AD split pick | Rakan AP engage+ peel | Rammus AP engage frontline | RekSai AD early pick
Rell AP engage+ frontline | Renata AP peel+ | Renekton AD early+ frontline | Rengar AD pick | Riven AD split dive
Rumble AP engage early | Ryze AP scaling | Samira AD dive | Sejuani AP engage+ frontline | Senna AD poke scaling
Seraphine AP peel engage poke | Sett AD engage frontline | Shaco AD pick early | Shen AP frontline peel split
Shyvana MIX frontline scaling | Singed AP frontline split | Sion AD frontline+ engage | Sivir AD scaling
Skarner AP engage+ frontline pick | Smolder AD scaling+ poke | Sona AP peel scaling | Soraka AP peel+
Swain AP frontline | Sylas AP dive | Syndra AP pick | TahmKench AP peel+ frontline | Taliyah AP pick poke
Talon AD pick early | Taric AP peel+ engage | Teemo AP split | Thresh AP pick+ peel | Tristana AD scaling dive
Trundle AD split frontline | Tryndamere AD split+ | TwistedFate AP pick+ | Twitch AD scaling | Udyr MIX frontline
Urgot AD frontline | Varus AD poke+ pick | Vayne AD scaling+ | Veigar AP scaling | Velkoz AP poke+ | Vex AP engage pick
Vi AD engage pick | Viego AD dive | Viktor AP poke scaling | Vladimir AP scaling dive | Volibear MIX frontline dive
Warwick AD dive early | Xayah AD scaling | Xerath AP poke+ | XinZhao AD dive early | Yasuo AD scaling dive
Yone AD dive scaling | Yorick AD split+ | Yunara AD scaling | Yuumi AP peel | Zac AP engage+ frontline
Zed AD pick split | Zeri AD scaling | Ziggs AP poke+ | Zilean AP peel | Zoe AP pick poke | Zyra AP poke peel
"""
# Riot's class tags, for champions without a label above.
CLASS_TAGS = {"Tank": "frontline", "Fighter": "split", "Assassin": "pick", "Mage": "poke",
              "Marksman": "scaling", "Support": "peel"}
AP_SHARE = {"AD": 0.1, "AP": 0.9, "MIX": 0.5}


def parse_labels(text=LABELS):
    out = {}
    for entry in text.replace("\n", "|").split("|"):
        if not entry.strip():
            continue
        key, dmg, *tags = entry.split()
        out[key] = {"dmg": dmg, "tags": {t.rstrip("+"): 2 if t.endswith("+") else 1 for t in tags}}
    return out


def magic_shares(min_games=MIN_STAT_GAMES):
    """{champion key: share of champion damage that is magic} from collected games."""
    if not DB.exists():
        from riot.model import read_snapshot   # no collected games here: the committed summary, if any
        return (read_snapshot() or {}).get("magic", {})
    db = sqlite3.connect(DB, timeout=60)
    if not db.execute("select 1 from sqlite_master where name='stats'").fetchone():
        return {}
    data = json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"]
    by_id = {int(i): c["key"] for i, c in data.items()}
    rows = db.execute("select p.champion_id, count(*), sum(s.physical), sum(s.magic), sum(s.true_dmg) "
                      "from stats s join picks p using (match_id, team, position) group by p.champion_id")
    return {by_id.get(cid, str(cid)): m / (ph + m + t) for cid, n, ph, m, t in rows
            if n >= min_games and ph + m + t}


def profiles():
    """{champion key: {"ap": magic damage share, "tags": {tag: weight}, "source": "label"|"class"}}"""
    labels = parse_labels()
    shares = magic_shares()
    out = {}
    for c in json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"].values():
        lab = labels.get(c["key"])
        if lab:
            tags, ap, src = lab["tags"], AP_SHARE[lab["dmg"]], "label"
        else:
            tags = {CLASS_TAGS[t]: 1 for t in c.get("tags", []) if t in CLASS_TAGS}
            ap, src = (0.8 if "Mage" in c.get("tags", []) else 0.2), "class"
        out[c["key"]] = {"ap": shares.get(c["key"], ap), "tags": tags, "source": src}
    return out


def team(picks, prof):
    """What a set of picks adds up to. picks: champion keys (roles not needed)."""
    score = collections.Counter()
    for c in picks:
        score.update(prof.get(c, {}).get("tags", {}))
    n = len(picks)
    ap = sum(prof.get(c, {}).get("ap", 0.5) for c in picks) / n if n else 0.5
    arch = {a: score[a] for a in ARCHETYPES}
    top = max(ARCHETYPES, key=lambda a: arch[a]) if n else None
    return {"archetypes": arch, "identity": top if n and arch[top] >= 3 else None,
            "frontline": sum(1 for c in picks if "frontline" in prof.get(c, {}).get("tags", {})),
            "curve": score["scaling"] - score["early"], "ap": ap, "picks": n}


def warnings(mine, theirs, curve=True):
    """Short coaching notes about one side's draft. curve=False drops the early/late notes."""
    out = []
    if mine["picks"] >= 3 and not 0.2 <= mine["ap"] <= 0.8:
        physical = mine["ap"] < 0.2
        out.append(t(f"피해가 {'물리' if physical else '마법'}에 몰려 있어요 (마법 {mine['ap']:.0%}): 상대가 방어 아이템 하나로 대응할 수 있어요.",
                     f"Damage is mostly {'physical' if physical else 'magic'} ({mine['ap']:.0%} magic): "
                     "one defensive item type answers it."))
    if mine["picks"] >= 4 and mine["frontline"] == 0:
        out.append(no_frontline())
    if mine["picks"] >= 4 and mine["archetypes"]["engage"] == 0 and mine["archetypes"]["pick"] < 2:
        out.append(t("먼저 싸움을 열 수단이 없어요: 이니시 챔피언을 고려하세요.",
                     "No way to start fights: consider an engage champion."))
    if not curve:
        return out
    if theirs["picks"] >= 3 and theirs["curve"] - mine["curve"] >= 3:
        out.append(t("상대가 후반에 훨씬 강해요: 초반 오브젝트와 25분 전 승부가 필요해요.",
                     "They scale much better: win early objectives and end before 25 minutes."))
    if theirs["picks"] >= 3 and mine["curve"] - theirs["curve"] >= 3:
        out.append(t("우리가 후반에 강해요: 초반을 버티면 유리해져요.",
                     "We scale better: survive the early game and the draft takes over."))
    return out


def no_frontline():
    return t("앞라인이 없어요: 한타에서 맞아 줄 챔피언이 필요해요.",
             "No front line: the team needs someone to absorb damage in teamfights.")


def gain_codes(before, after):
    """What a pick adds to a draft: [(archetype, +points)], then "frontline" (first front-liner) and
    "balance" (evens out the damage type)."""
    out = []
    for a in ARCHETYPES:
        d = after["archetypes"][a] - before["archetypes"][a]
        if d >= 2 or (d == 1 and after["archetypes"][a] >= 3):
            out.append((a, d))
    if after["frontline"] > before["frontline"] and before["frontline"] == 0:
        out.append(("frontline", None))
    if before["picks"] >= 2 and abs(after["ap"] - 0.5) + 0.1 < abs(before["ap"] - 0.5):
        out.append(("balance", None))
    return out


def gains(before, after, codes=None):
    """The reasons from gain_codes as short labels in the response language ("돌격+2", "앞라인 보강", ...)."""
    words = {"frontline": t("앞라인 보강", "Adds front line"), "balance": t("피해 유형 균형", "Balances damage type")}
    return [words[a] if d is None else f"{label(a)}+{d}"
            for a, d in (gain_codes(before, after) if codes is None else codes)]


def features(mine, theirs):
    """Numbers the comp model learns from, for one side against the other."""
    a, b = mine["archetypes"], theirs["archetypes"]
    f = [a[x] - b[x] for x in ARCHETYPES]
    f += [a[x] * b[y] - b[x] * a[y] for i, x in enumerate(ARCHETYPES) for y in ARCHETYPES[i + 1:]]
    f += [mine["frontline"] - theirs["frontline"], mine["curve"] - theirs["curve"],
          abs(theirs["ap"] - 0.5) - abs(mine["ap"] - 0.5)]
    return f


FEATURE_NAMES = ([f"{KO[x]}" for x in ARCHETYPES]
                 + [f"{KO[x]}×{KO[y]}" for i, x in enumerate(ARCHETYPES) for y in ARCHETYPES[i + 1:]]
                 + ["앞라인", "후반 성향", "피해 균형"])
