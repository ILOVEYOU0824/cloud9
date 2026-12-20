"""What each champion's skills do, and concrete skill-by-skill advice for a matchup.

Reads cache/skills.json (from `python -m riot.ddragon`: Riot's own Data Dragon text). Each skill is tagged
from its English description (dash, hard CC, slow, shield, heal, untargetable, spell shield, stealth,
CC immunity); the advice names the actual skills (Korean or English names, see riot.i18n) and their level-1
cooldowns.
Usage: python -m riot.skills Ahri   (print one champion's tags, to check the classifier)
"""
import json
import pathlib
import re
import sys

from riot.i18n import is_en, t
from riot.model import ROOT

SKILLS = ROOT / "cache" / "skills.json"
ULT_WAIT = 20   # seconds: shorter ultimates (Kassadin, Anivia, Samira, ...) get no "wait for it" advice

PATTERNS = {
    "dash": r"\bdash|\bleap|\blunge|\bblink|teleport|\bjumps?\b|\bhops?\b|launch(es)? (him|her|it)self|charges? (forward|toward|at)|\bvault|\bflies\b|\bflip",
    "hard_cc": r"\bstun|knock(s|ing|ed)? (up|back|aside|them|enemies|the|all|nearby)|into the air|airborne|\broot|\bsnare"
               r"|suppress|\bcharm|\btaunt|\bfear|\bflee|\bsleep|polymorph|critter|immobiliz|\bdrowsy|\bfling"
               r"|\bbinds?\b|launching (nearby )?enemies|throwing enemies|knocking (them|back|up|enemies)"
               r"|\bpull(s|ing)? (the |an |them|enemies|target|all|champions|nearby|it)",
    "slow": r"\bslow|steal(s|ing)? (\w+ )?move speed",
    "silence": r"silenc",
    "shield": r"(?<!spell )\bshield",
    "heal": r"\bheal(s|ing|ed)?\b|restores? (\w+ )?health|regenerat",
    "untargetable": r"untargetable|invulnerab|stasis",
    "spell_shield": r"spell shield|blocks? (all )?(enemy |incoming )?(projectiles|the next|abilities)"
                    r"|blocks? a single (enemy )?ability|absorbs (\w+ )*?disabling effects",
    "stealth": r"invisib|camouflag|stealth",
    "cc_immune": r"unstoppable|immune to (crowd control|disables|slows)|(removes?|removing) (all )?(crowd control|disables|debuffs)"
                 r"|cleans|cure crowd control",
}
TAG_KO = {"dash": "돌진", "hard_cc": "강한 CC", "slow": "둔화", "silence": "침묵", "shield": "보호막", "heal": "회복",
          "untargetable": "무적·지정 불가", "spell_shield": "스킬 막기", "stealth": "은신", "cc_immune": "CC 면역"}
TAG_EN = {"dash": "dash", "hard_cc": "hard CC", "slow": "slow", "silence": "silence", "shield": "shield", "heal": "heal",
          "untargetable": "untargetable", "spell_shield": "spell shield", "stealth": "stealth", "cc_immune": "CC immune"}
SLOT_KO = {"Q": "Q", "W": "W", "E": "E", "R": "궁(R)"}


def tag_names():
    return t(TAG_KO, TAG_EN)


# Hand-checked corrections where the keyword patterns misread Riot's text: {champion: {slot: {"add", "remove"}}}.
TAG_FIXES = pathlib.Path(__file__).resolve().parent / "skill_tag_fixes.json"


def tags_of(text):
    text = (text or "").lower()
    return [t for t, p in PATTERNS.items() if re.search(p, text)]


def load():
    """{champion key: {"passive", "spells": [{slot, name, desc, cd, range, tags}], "allytips", "enemytips"}}"""
    if not SKILLS.exists():
        return {}
    data = json.loads(SKILLS.read_text(encoding="utf-8"))["champions"]
    names = {k: c["ko"] for k, c in ((c["key"], c) for c in json.loads(
        (ROOT / "cache" / "champions.json").read_text(encoding="utf-8"))["champions"].values())}
    fixes = json.loads(TAG_FIXES.read_text(encoding="utf-8")) if TAG_FIXES.exists() else {}
    for key, c in data.items():
        for s in c["spells"]:
            s["tags"] = tags_of(s["en"])
            fix = fixes.get(key, {}).get(s["slot"], {})
            s["tags"] = [t for t in s["tags"] if t not in fix.get("remove", [])] + \
                [t for t in fix.get("add", []) if t not in s["tags"] and t in PATTERNS]
        c["passive"]["tags"] = tags_of(c["passive"]["en"])
        # Data Dragon has a few copied tips (K'Sante's are Lee Sin's): drop tips about another champion.
        own = names.get(key, "")
        others = [n for k, n in names.items() if k != key and n not in own]
        for f in ("allytips", "enemytips"):
            keep = [i for i, tip in enumerate(c[f]) if own in tip or not any(n in tip for n in others)]
            en = c.get(f + "_en", [])
            if len(en) == len(c[f]):   # the same tips in the same order (true for every champion in 16.24.1)
                c[f + "_en"] = [en[i] for i in keep]
            c[f] = [c[f][i] for i in keep]
    return data


def tips(c, kind):
    """A champion's Riot tips (kind "allytips" or "enemytips") in the response language."""
    return c.get(kind + "_en", c.get(kind, [])) if is_en() else c.get(kind, [])


def spell_name(s):
    return (s.get("name_en") or s["name"]) if is_en() else s["name"]


def localized(c):
    """One champion's skills.json entry for the champion page, in the response language."""
    if not c or not is_en():
        return c
    loc = lambda x: {**x, "name": spell_name(x), "desc": x.get("en") or x["desc"]}
    return {**c, "passive": loc(c["passive"]), "spells": [loc(x) for x in c["spells"]],
            "allytips": tips(c, "allytips"), "enemytips": tips(c, "enemytips")}


def josa(word, pair):
    """Attach the right Korean particle: josa("매혹", "으로/로") -> "매혹으로". Looks at the last Hangul syllable."""
    with_final, without = pair.split("/")
    # Korean reads the particle against the word before a trailing note: '파동'(쿨타임 14초)[CC] -> 파동이.
    head = re.sub(r"(\s*(\([^()]*\)|\[[^\[\]]*\]))+$", "", word)
    last = next((ch for ch in reversed(head) if "가" <= ch <= "힣"), None)
    final = (ord(last) - 0xAC00) % 28 if last else 0
    if with_final == "으로" and final == 8:   # ㄹ final takes 로
        return word + without
    return word + (with_final if final else without)


def name(champ, s):
    return f"{champ} {t(SLOT_KO[s['slot']], s['slot'])} '{spell_name(s)}'"


def waits(s):
    """An ultimate worth waiting out: Kassadin's (5 s) or Anivia's (4 s) is never 'down' long enough to fight in."""
    return not s["cd"] or s["cd"][0] >= ULT_WAIT


def label(champ, s):
    cd = s["cd"][0] if s["cd"] else None
    return name(champ, s) + (t(f"(쿨타임 {cd:g}초)", f" ({cd:g}s cooldown)") if cd else "")


def find(spells, *tags, ult=None):
    """Spells with any of the tags; ult=False skips R, ult=True keeps only R. Shorter cooldown first."""
    out = [s for s in spells if set(tags) & set(s["tags"]) and (ult is None or (s["slot"] == "R") == ult)]
    return sorted(out, key=lambda s: s["cd"][0] if s["cd"] else 0)


def lane_advice(data, mine, theirs, ko, n=5, pos=None):
    """Concrete lines for our champion against theirs, naming the skills. pos JUNGLE: no minion-wave wording."""
    a, b = data.get(mine), data.get(theirs)
    if not a or not b:
        return []
    me, them = ko(mine), ko(theirs)
    out = []
    # "Wait until it is down" needs a window: skip CC that is back within a few seconds (Sejuani E is 1.5 s).
    their_cc = [s for s in find(b["spells"], "hard_cc", ult=False) if s["cd"] and s["cd"][0] >= 5]
    our_dash = find(a["spells"], "dash", ult=False)
    our_block = find(a["spells"], "spell_shield", "untargetable", ult=False)   # laning: no 2-minute ultimates
    our_cc = find(a["spells"], "hard_cc", ult=False) or find(a["spells"], "hard_cc")
    their_dash = find(b["spells"], "dash")
    their_dodge = find(b["spells"], "untargetable", "spell_shield")
    if their_cc:
        cc = their_cc[0]
        if our_block:
            out.append(t(f"{josa(label(them, cc), '은/는')} {josa(name(me, our_block[0]), '으로/로')} 피하거나 막을 수 있어요. "
                         "막은 직후가 딜교환 타이밍이에요.",
                         f"{label(them, cc)} can be dodged or blocked with {name(me, our_block[0])}. "
                         "Trade right after you block it."))
        elif our_dash:
            out.append(t(f"{josa(label(them, cc), '이/가')} 빠진 걸 확인한 직후 {josa(name(me, our_dash[0]), '으로/로')} 붙어서 딜교환하세요.",
                         f"Wait for {label(them, cc)} to be used, then go in with {name(me, our_dash[0])} and trade."))
        elif pos == "JUNGLE":
            out.append(t(f"{label(them, cc)}에 맞으면 크게 손해예요. 교전 전에 이 스킬이 빠졌는지 먼저 확인하세요.",
                         f"Getting hit by {label(them, cc)} loses the fight. Check that it is down before you commit."))
        else:
            out.append(t(f"{label(them, cc)}에 맞으면 크게 손해예요. 미니언 뒤에 서서 피하고, 빠진 직후에만 딜교환하세요.",
                         f"Getting hit by {label(them, cc)} costs you the trade. Stand behind minions to dodge it "
                         "and trade only once it is down."))
    if their_dash and our_cc:
        out.append(t(f"상대가 {josa(label(them, their_dash[0]), '으로/로')} 들어오면 {josa(name(me, our_cc[0]), '으로/로')} 끊으세요.",
                     f"When they go in with {label(them, their_dash[0])}, interrupt with {name(me, our_cc[0])}."))
    if their_dodge and our_cc:
        out.append(t(f"상대는 {josa(label(them, their_dodge[0]), '으로/로')} 우리 스킬을 피할 수 있어요. "
                     f"{josa(name(me, our_cc[0]), '은/는')} 그 스킬을 쓴 뒤에 쓰세요.",
                     f"They can dodge our skills with {label(them, their_dodge[0])}. "
                     f"Hold {name(me, our_cc[0])} until that skill is down."))
    heal = find(b["spells"], "heal") + ([b["passive"]] if "heal" in b["passive"]["tags"] else [])
    if heal:
        out.append(t(f"{josa(them, '은/는')} {josa(chr(39) + heal[0]['name'] + chr(39), '으로/로')} 체력을 회복해요. "
                     "짧게 끊어 치는 딜교환은 불리하니, 치유 감소(중상) 아이템을 일찍 사세요.",
                     f"{them} heals with '{spell_name(heal[0])}'. Short trades favor them: buy Grievous Wounds early."))
    stealth = find(b["spells"], "stealth")
    if stealth:
        out.append(t(f"상대는 {josa(label(them, stealth[0]), '으로/로')} 은신해요. 제어 와드나 예언자의 렌즈를 준비하세요.",
                     f"They go invisible with {label(them, stealth[0])}. Carry Control Wards or Oracle Lens."))
    r = next((s for s in b["spells"] if s["slot"] == "R" and waits(s)), None)
    if r:
        kind = "/".join(tag_names()[x] for x in r["tags"] if x in ("hard_cc", "dash", "untargetable", "stealth"))
        out.append(t(f"6레벨부터 {josa(label(them, r) + (f'[{kind}]' if kind else ''), '을/를')} 조심하세요. "
                     "쓴 걸 보면 그 쿨타임 동안이 우리 기회예요.",
                     f"From level 6, watch for {label(them, r)}" + (f" [{kind}]" if kind else "")
                     + ". Once it is used, its cooldown is your window."))
    return out[:n]


def fight_keys(data, mine, theirs, ko, n=3):
    """Teamfight: the enemy ultimates and CC that decide fights, and ours that start them."""
    out = []
    enemy = [(c, s) for c in theirs for s in data.get(c, {}).get("spells", [])
             if s["slot"] == "R" and waits(s) and {"hard_cc", "dash", "untargetable"} & set(s["tags"])]
    enemy = sorted(enemy, key=lambda x: -("hard_cc" in x[1]["tags"]))[:n]
    if enemy:
        ults = ", ".join(label(ko(c), s) for c, s in enemy)
        out.append(t(f"상대 핵심 궁극기: {ults}. " + ("이 스킬이" if len(enemy) == 1 else "이 중 하나가") + " 빠진 직후에 싸움을 여세요.",
                     f"Key enemy ultimate{'s' if len(enemy) > 1 else ''}: {ults}. Start fights right after "
                     + ("it is" if len(enemy) == 1 else "one of them is") + " down."))
    ours = [(c, s) for c in mine for s in data.get(c, {}).get("spells", [])   # untargetable ults are for escaping
            if s["slot"] == "R" and "hard_cc" in s["tags"] and "untargetable" not in s["tags"]][:2]
    if ours:
        out.append(t(f"우리 한타 시작 스킬: {', '.join(label(ko(c), s) for c, s in ours)}. 상대 주 딜러가 묶이는 각에 쓰세요.",
                     f"Our teamfight starter{'s' if len(ours) > 1 else ''}: {', '.join(label(ko(c), s) for c, s in ours)}. "
                     f"Use {'them' if len(ours) > 1 else 'it'} when {'they' if len(ours) > 1 else 'it'} can lock down their main carry."))
    cleanse = [(c, s) for c in theirs for s in data.get(c, {}).get("spells", []) if "cc_immune" in s["tags"]]
    if cleanse:
        c, s = cleanse[0]
        out.append(t(f"{josa(label(ko(c), s), '은/는')} CC를 무시하거나 풀어요. 이 스킬을 쓴 뒤에 우리 CC를 쓰세요.",
                     f"{label(ko(c), s)} ignores or removes CC. Use our CC after it is spent."))
    return out


if __name__ == "__main__":
    data = load()
    for key in sys.argv[1:]:
        c = data[key]
        print(key, "P", c["passive"]["name"], c["passive"]["tags"])
        for s in c["spells"]:
            print(key, s["slot"], s["name"], s["cd"][0] if s["cd"] else None, s["tags"])
