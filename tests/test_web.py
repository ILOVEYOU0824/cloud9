import json
import pathlib
import shutil
import subprocess
import unittest

PAGE = pathlib.Path(__file__).resolve().parents[1] / "web" / "index.html"


class WebTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_script_parses(self):
        # A stray bracket in the page breaks the whole dashboard with no Python test noticing.
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "new Function(h.match(/<script>([\\s\\S]*)<\\/script>/)[1]);")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_champion_name_search(self):
        # At the venue a coach types fast: initials and unambiguous starts resolve, ambiguous or wrong text does not.
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// champion name search')[1].split('// end champion name search')[0];"
                 "const META = {champions: [{key: 'Azir', ko: '아지르', en: 'Azir'}, {key: 'Ahri', ko: '아리', en: 'Ahri'},"
                 " {key: 'Orianna', ko: '오리아나', en: 'Orianna'}, {key: 'Aurora', ko: '오로라', en: 'Aurora'}, {key: 'Ezreal', ko: '이즈리얼', en: 'Ezreal'}]};"
                 "const byName = {'아지르': 'Azir', 'azir': 'Azir', '아리': 'Ahri', 'ahri': 'Ahri', '오리아나': 'Orianna', '오로라': 'Aurora'};"
                 "const r = new Function('META', 'byName', code + 'return [resolve, candidates];')(META, byName);"
                 "const got = ['ㅇㅈㄹ', 'ㅇㅈㄹㅇ', 'ㅇㅈ', '오리', 'Ori', '아리', '아', 'ㅇ', '오', 'zz', ' 아 지 르 '].map((x) => r[0](x) || '-');"
                 "console.log(JSON.stringify(got));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '["Azir","Ezreal","-","Orianna","Orianna","Ahri","-","-","-","-","Azir"]')

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_series_bans_follow_the_team_across_side_swaps(self):
        # Game 1 C9 blue / TL red; game 2 they swap: TL's game-1 bans now belong to blue.
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.slice(h.indexOf('const seriesBans'), h.indexOf('// Earlier games of this series'));"
                 "const draft = {teams: {blue: 'TL', red: 'C9'}}; const sideKo = (s) => s;"
                 "const tag = (side) => draft.teams[side] || sideKo(side);"
                 "const series = {history: [{blue: 'C9', red: 'TL', bans: {blue: ['Vi', null], red: ['Azir']}}]};"
                 "const f = new Function('draft', 'tag', 'series', code + 'return seriesBans;')(draft, tag, series);"
                 "console.log(JSON.stringify(f()));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '{"blue":[["Azir"]],"red":[["Vi"]]}')

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_series_pool_helpers(self):
        # Bo5 after two games: up to 3 left; each locked pick knows the game and the team that used it.
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// series pool helpers')[1].split('// end series pool helpers')[0];"
                 "const $ = () => ({value: '5'});"
                 "const series = {history: [{game: 1, blue: 'C9', red: 'TL', picks: {blue: ['Vi'], red: ['Azir']}},"
                 " {game: 2, blue: 'TL', red: 'C9', picks: {blue: ['Ahri', null], red: ['Rell']}}]};"
                 "const r = new Function('$', 'series', code + 'return [gamesLeft(), usedIn()];')($, series);"
                 "console.log(JSON.stringify(r));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '[3,{"Vi":{"game":1,"team":"C9"},"Azir":{"game":1,"team":"TL"},'
                                           '"Ahri":{"game":2,"team":"TL"},"Rell":{"game":2,"team":"C9"}}]')

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_phase_guide_covers_every_step_and_names_open_lanes(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// phase guide')[1].split('// end phase guide')[0];"
                 "const META = {order: [...'FSFSFSFSSFFSSFSFSFFS'].map((x) => [x]), positions: ['TOP', 'JUNGLE']};"
                 "const draft = {roles: {blue: {Vi: 'TOP'}, red: {}}};"
                 "const f = new Function('META', 'draft', 't', 'posKo', code + 'return phaseGuide;')(META, draft, (k, e) => e, (p) => p);"
                 "const d = (i) => ({state: {next: {index: i, side: 'FSFSFSFSSFFSSFSFSFFS'[i] === 'F' ? 'blue' : 'red'}, blue_picks: ['Vi'], red_picks: ['Azir']},"
                 " roles: {blue: {Vi: 'JUNGLE'}, red: {Azir: 'TOP'}}, pools: {blue: [{pos: 'JUNGLE', player: 'Blaber'}], red: []}});"
                 "const all = [...Array(20).keys()].map((i) => f(d(i)));"
                 "console.log(JSON.stringify([all.map((x) => x[0]), all[12][1].slice(0, 32), all[13][1].slice(0, 23)]));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        labels, them, us = json.loads(r.stdout)
        self.assertEqual(labels, [f"First bans {i}/6" for i in range(1, 7)] + ["First pick", "Double pick 1/2", "Double pick 2/2",
                         "Double pick 1/2", "Double pick 2/2", "Last pick before the second bans"] + [f"Second bans {i}/4" for i in range(1, 5)]
                         + ["Fourth pick", "Double pick 1/2", "Double pick 2/2", "Last pick"])
        self.assertEqual(them, "They still need JUNGLE (Blaber).")   # a role the coach fixed by hand wins over the detected one
        self.assertEqual(us, "They still need JUNGLE.")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_only_a_series_with_bans_picks_or_games_is_offered_to_continue(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// series progress')[1].split('// end series progress')[0];"
                 "const store = {bad: '{', teams: '{\"draft\":{\"teams\":{\"blue\":\"T1\"},\"actions\":[]}}',"
                 " mid: '{\"draft\":{\"actions\":[\"Vi\"]}}', next: '{\"draft\":{\"actions\":[]},\"history\":[{}]}'};"
                 "const f = new Function('localStorage', code + 'return (k) => progress(saved(k));')({getItem: (k) => store[k] ?? null});"
                 "console.log(JSON.stringify(['none', 'bad', 'teams', 'mid', 'next'].map(f)));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "[false,false,false,true,true]")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_real_game_check_counts_the_favourite_on_either_side(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// proof stats')[1].split('// end proof stats')[0];"
                 "const f = new Function('t', 'nG', code + 'return sureness;')((k) => k, String);"
                 "const g = (blue_win, blue_won) => ({blue_win, blue_won});"
                 "console.log(JSON.stringify(f([g(.65, true), g(.35, false), g(.32, true), g(.7, true)]).map((b) => [b.lo, b.n, b.won.toFixed(2)])));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '[[0.6,3,"0.67"],[0.7,1,"1.00"]]')

    def test_summary_copy_guards_a_partial_plan(self):
        # Mid-draft the plan holds only the matchup matrix: "Copy summary" used to throw on plan.blue.lanes.
        page = PAGE.read_text(encoding="utf-8")
        body = page.split("function summary(d) {")[1].split("\n}\n")[0]
        self.assertIn("d.plan.blue.lanes)", body.split("d.plan.blue.lanes\n")[0])

    def test_children_go_through_fill(self):
        # replaceChildren prints a null card as the text "null"; fill() drops it. Only fill itself may call it.
        self.assertEqual(PAGE.read_text(encoding="utf-8").count(".replaceChildren("), 1)


if __name__ == "__main__":
    unittest.main()
