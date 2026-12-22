import json
from html.parser import HTMLParser
import pathlib
import shutil
import subprocess
import unittest

PAGE = pathlib.Path(__file__).resolve().parents[1] / "web" / "index.html"


class WebTest(unittest.TestCase):
    def test_accessible_draft_markup(self):
        class Elements(HTMLParser):
            def __init__(self):
                super().__init__()
                self.elements = []

            def handle_starttag(self, tag, attrs):
                self.elements.append((tag, dict(attrs)))

        page = Elements()
        page.feed(PAGE.read_text(encoding="utf-8"))
        tabs = [a for _, a in page.elements if a.get("role") == "tab"]
        panels = {a.get("id"): a for _, a in page.elements if a.get("role") == "tabpanel"}
        self.assertEqual(len(tabs), 4)
        for tab in tabs:
            self.assertEqual(panels[tab["aria-controls"]]["aria-labelledby"], tab["id"])
            self.assertEqual(tab.get("tabindex", "0"), "0" if tab["aria-selected"] == "true" else "-1")
        regions = {a.get("id"): a for _, a in page.elements}
        self.assertEqual(regions["draft-announcement"].get("role"), "status")
        self.assertEqual(regions["draft-error"].get("role"), "alert")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_keyboard_navigation_and_draft_focus(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = 'function tabKeydown' + h.split('function tabKeydown')[1].split('async function init')[0];"
                 "let active = -1, focused = -1, prevented = 0;"
                 "const tabs = [0,1,2,3].map(i => ({click: () => active = i, focus: () => focused = i}));"
                 "const document = {querySelectorAll: () => tabs};"
                 "const f = new Function('document', code + '; return tabKeydown;')(document);"
                 "const run = (i,key) => { f({target:tabs[i], key, preventDefault:()=>prevented++}); return [active,focused,prevented]; };"
                 "const tabResults = [run(3,'ArrowRight'),run(0,'ArrowLeft'),run(2,'Home'),run(0,'End'),run(1,'Tab')];"
                 "const chooseCode = 'function choose' + h.split('function choose')[1].split('// The one reason')[0];"
                 "const choice = (actions, source, key) => { let focus = '';"
                 " const input = {value: 'text', matches: () => true, closest: () => true, focus: () => focus = 'choose'}, undo = {focus: () => focus = 'undo'};"
                 " const doc = {activeElement: source === 'input' ? input : {matches: () => true, closest: () => source === 'card'}};"
                 " const draft = {actions: [...actions], locked: ['locked']};"
                 " const f = new Function('document','$','draft','last','META','update',chooseCode + '; return choose;')"
                 "  (doc, id => id === 'choose' ? input : undo, draft, {state: {next: {}}}, {order: [0,1]}, () => {});"
                 " f(key); return [focus,draft.actions.length,input.value]; };"
                 "console.log(JSON.stringify([tabResults, [choice([],'card','A'),choice(['A'],'input','B'),"
                 " choice([],'other','A'),choice([],'card','locked')]]));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [
            [[0, 0, 1], [3, 3, 2], [0, 0, 3], [3, 3, 4], [3, 3, 4]],
            [["choose", 1, ""], ["undo", 2, ""], ["", 1, ""], ["", 0, "text"]],
        ])
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = 'function nextGame' + h.split('function nextGame')[1].split('$(\"best-of\").addEventListener')[0];"
                 "async function run(need, focused, moved, needAfter) { let target = ''; const body = {};"
                 " const document = {body, activeElement: {id: focused ? 'win-blue' : 'other'}};"
                 " const draft = {actions: ['A'], locked: [], roles: {}}; const series = {wins: {}, history: []};"
                 " const last = {state: {blue_picks: ['A'], red_picks: ['B'], blue_bans: [], red_bans: []}};"
                 " const update = () => { document.activeElement = moved ? {} : body; return Promise.resolve(); };"
                 " const f = new Function('META','document','$','draft','series','last','update','tag','seriesOver',"
                 " 'let game = 1;' + code + '; return recordWin;')"
                 " ({order: ['x']}, document, id => ({focus: () => target = id}), draft, series, last, update, s => s, () => series.wins.blue >= need);"
                 " f('blue'); f('blue'); need = needAfter || need; f('blue'); await Promise.resolve(); return [target,draft.actions.length,draft.locked.length,series.history.length]; }"
                 "Promise.all([run(2,true,false),run(1,true,false),run(2,false,false),run(2,true,true),run(1,false,false,3)])"
                 ".then(x => console.log(JSON.stringify(x))); ")
        # The last run: Bo3 over, then switched to Bo5 with the final board still shown: the game stays recorded once.
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["choose", 0, 2, 1], ["undo", 1, 0, 1], ["", 0, 2, 1], ["", 0, 2, 1], ["", 1, 0, 1]])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_wrong_winner_can_be_undone(self):
        # Both ways it can happen: the series went on to the next game, or it ended with the board still shown.
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = 'function nextGame' + h.split('function nextGame')[1].split('$(\"best-of\").addEventListener')[0];"
                 "const run = (need) => { const draft = {first: 'blue', actions: ['A'], locked: ['L'], roles: {blue: {}, red: {}}, teams: {blue: 'T', red: 'U'}, goals: {}, subs: {}};"
                 " const series = {wins: {}, history: []}, last = {state: {blue_picks: ['A'], red_picks: ['B'], blue_bans: [], red_bans: []}};"
                 " const f = new Function('META','document','$','draft','series','last','update','tag','seriesOver','let game = 1;' + code + '; return {recordWin, undoResult, canUndoResult, game: () => game};')"
                 "  ({order: ['x']}, {}, () => ({focus() {}}), draft, series, last, () => Promise.resolve(), s => s, () => series.wins.blue >= need);"
                 " f.recordWin('blue'); const after = [f.game(), draft.locked.length, f.canUndoResult()];"
                 " f.undoResult(); return [after, [f.game(), draft.actions, draft.locked, series.wins, series.history.length, f.canUndoResult()]]; };"
                 "console.log(JSON.stringify([run(2), run(1)]));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        back = [1, ["A"], ["L"], {}, 0, False]
        self.assertEqual(json.loads(r.stdout), [[[2, 3, True], back], [[1, 1, True], back]])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_computer_move_is_dropped_when_the_coach_changes_something(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = 'function autoMove' + h.split('function autoMove')[1].split('// What the picks and bans')[0];"
                 "const run = (change) => { let timer, got = null; const auto = {side: 'blue'}, draft = {begun: true, actions: [], locked: [], teams: {blue: 'A', red: 'B'}};"
                 " const d = {state: {next: {side: 'blue'}}, advice: {rows: [{key: 'K'}]}};"
                 " const [move, setReview] = new Function('document','draft','isAuto','$','last','autoSide','choose','setTimeout',"
                 "  'let review = null;' + code + '; return [autoMove, () => { review = {}; }];')"
                 "  ({querySelectorAll: () => []}, draft, s => s === auto.side, () => ({value: 'hard'}), d, 'blue', k => got = k, f => timer = f);"
                 " move(d); change(draft, auto, setReview); timer(); return got; };"
                 "console.log(JSON.stringify([run(() => 0), run((d, a) => a.side = ''), run((d) => d.teams = {blue: 'B', red: 'A'}),"
                 " run((d) => d.begun = false), run((d) => d.actions.push('X')), run((d,a,review) => review())]));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["K", None, None, None, None, None])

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
    def test_review_step_helpers(self):
        check = ("const h = require('fs').readFileSync(process.argv[1], 'utf8');"
                 "const code = h.split('// review helpers')[1].split('// end review helpers')[0];"
                 "const [body, rank, move, biggest, significant] = new Function(code + 'return [reviewBody, reviewRank, reviewMove, reviewBiggest, reviewSignificant];')();"
                 "const order = [['F','ban'],['S','pick'],['F','pick'],['S','ban'],['S','pick']];"
                 "const board = {first:'red', actions:['ban','bluePick','redPick','ban2','later'], locked:['old'],"
                 " roles:{blue:{bluePick:'TOP',later:'JUNGLE',ban:'MIDDLE'},red:{redPick:'TOP'}},"
                 " teams:{blue:'B',red:'A'},goals:{blue:'x'},subs:{blue:{TOP:'player'}}};"
                 "const history = [{game:1,blue:'A',red:'B',bans:{blue:['a',null],red:['b']}},"
                 " {game:2,blue:'B',red:'A',bans:{blue:['current'],red:[]},board},"
                 " {game:3,blue:'A',red:'B',bans:{blue:['future'],red:['future2']}}];"
                 "const original = JSON.stringify(history), early = body(history,1,2,order), late = body(history,1,3,order);"
                 "early.locked.push('changed'); early.teams.blue='changed'; early.series_bans.blue[0].push('changed');"
                 "const state = (blue_win,side) => ({blue_win,state:{next:{side}}});"
                 "const states = [state(.5,'blue'),state(.51,'red'),state(.49,'blue'),state(.491,'red'),state(.46,'blue'),state(.464,'blue')];"
                 "console.log(JSON.stringify({earlyRoles:early.roles,lateRoles:late.roles,bans:late.series_bans,"
                 " actions:late.actions,locked:late.locked,unchanged:original===JSON.stringify(history),"
                 " ranks:[rank({rows:[{key:'b'},{key:'c'}],all:[{key:'a'},{key:'b'},{key:'c'},{key:'d'}]},'b'),rank({rows:[{key:'b'},{key:'c'}],all:[{key:'a'},{key:'b'}]},'a'),rank({all:[{key:'a'}]},'z')],"
                 " moves:[move(.5,.52,'blue'),move(.5,.52,'red')],biggest:biggest(states,board.actions),"
                 " boundary:[significant(.503-.5),significant(.00299)]}));")
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["earlyRoles"], {"blue": {"bluePick": "TOP"}, "red": {}})
        self.assertEqual(got["lateRoles"], {"blue": {"bluePick": "TOP"}, "red": {"redPick": "TOP"}})
        self.assertEqual(got["bans"], {"blue": [["b"]], "red": [["a"]]})
        self.assertEqual(got["actions"], ["ban", "bluePick", "redPick"])
        self.assertEqual(got["locked"], ["old"])
        self.assertTrue(got["unchanged"])
        self.assertEqual(got["ranks"], [1, 3, None])   # as recommended; below the recommended ones; not in the list
        self.assertAlmostEqual(got["moves"][0], .02)
        self.assertAlmostEqual(got["moves"][1], -.02)
        self.assertEqual([x["step"] for x in got["biggest"]], [4, 2, 1])
        self.assertAlmostEqual(got["biggest"][0]["move"], .031)
        self.assertEqual(got["boundary"], [True, False])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_only_saved_boards_offer_review(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const code = 'function renderHistory' + h.split('function renderHistory')[1].split('function reviewState')[0];
const entry = (game, board) => ({game, board, winner:'<winner>',blue:'<blue>',red:'red',bans:{blue:[],red:[]},picks:{blue:[],red:[]}});
const series = {history:[entry(1,null),entry(2,{actions:['X']})]}, box = {}; let opened = null;
const el = (tag,attrs,...children) => ({tag,attrs,children:children.flat().filter(x=>x!=null)});
const fill = (node,...children) => { node.children = children; };
new Function('series','$','fill','el','t','ko','sideKo','openReview',code + ';renderHistory();')
  (series,()=>box,fill,el,(k,e)=>e,x=>x,x=>x,i=>opened=i);
const games = box.children[1].children, buttons = games.map(g=>g.children.filter(x=>x.tag==='button'));
buttons[1][0].attrs.on.click();
console.log(JSON.stringify([buttons.map(b=>b.length),opened,games[0].children[0].attrs.text]));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [[0, 1], 1, "Game 1 · <winner> won"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_review_requests_ignore_stale_results_and_retry_failures(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const helpers = h.split('// review helpers')[1].split('// end review helpers')[0];
const code = 'function reviewState' + h.split('function reviewState')[1].split('$("review").addEventListener')[0];
const pending = [], nodes = {};
const $ = id => nodes[id] ||= {setAttribute() {}};
const fill = (node, ...children) => { if (children.some(Array.isArray)) throw Error('fill received an array'); node.children = children; };
const el = (tag, attrs = {}, ...children) => ({tag, attrs, children});
const api = (path, body) => new Promise((resolve, reject) => pending.push({n: body.actions.length, resolve, reject}));
const META = {order: [['F','ban'],['S','ban'],['F','ban']]};
const make = () => ({history:[{blue:'A',red:'B',board:{first:'blue',actions:['A','B','C'],roles:{},locked:[]}}], index:0, step:1, ticket:0, cache:[], requests:[]});
const f = new Function('$','fill','el','api','META','t','ko','sideKo','champImg','pct','logo',
  'let review = null;' + helpers + code + ';return {set: r => review = r, go: goReview, summary: reviewSummary};')
  ($,fill,el,api,META,(k,e)=>e,x=>x,x=>x,x=>x,x=>String(x),x=>x);
const state = (n) => ({blue_win:.5+n*.01, state:{next:{side:n%2?'red':'blue',action:'ban'}}, advice:{rows:[],all:[]}});
const flush = () => new Promise(resolve => setImmediate(resolve));
const text = () => JSON.stringify($('review-step').children);
(async () => {
  const r = make(); f.set(r);
  const first = f.go(1), second = f.go(2);
  pending.find(x=>x.n===2).resolve(state(2)); pending.find(x=>x.n===1).resolve(state(1));
  await second; const shown = text();
  pending.find(x=>x.n===0).reject(new Error('old error')); await first;
  const staleFailure = text() === shown && shown.includes('2/3') && !shown.includes('old error');
  const third = f.go(3); pending.find(x=>x.n===3).reject(new Error('network')); await third;
  const errorShown = text().includes('network') && text().includes('Retry');
  const retry = f.go(3); pending.filter(x=>x.n===3).at(-1).resolve(state(3)); await retry;
  const retryShown = text().includes('3/3') && pending.filter(x=>x.n===3).length === 2;
  const sum = f.summary(r); pending.filter(x=>x.n===0).at(-1).reject(new Error('summary error')); await sum;
  const sumError = JSON.stringify($('review-summary-result').children).includes('summary error') && $('review-summary-button').hidden === false;
  const sumRetry = f.summary(r); pending.filter(x=>x.n===0).at(-1).resolve(state(0)); await sumRetry;
  const buttons = $('review-summary-result').children.filter(x=>x.tag==='button');
  const sumOK = buttons.length === 3 && $('review-summary-button').hidden === true;
  buttons[0].attrs.on.click(); await flush(); const jumpOK = r.step === 1 && text().includes('1/3');
  const other = make(); f.set(other); const old = f.go(1); f.set(make());
  const unchanged = text(); pending.filter(x=>x.n===0).at(-1).resolve(state(0)); pending.filter(x=>x.n===1).at(-1).resolve(state(1));
  await old; await flush();
  console.log(JSON.stringify([staleFailure,errorShown,retryShown,sumError,sumOK,jumpOK,text()===unchanged]));
})().catch(e => { console.error(e); process.exitCode = 1; });
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [True, True, True, True, True, True, True])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_computer_resumes_after_the_review(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const code = 'function showView' + h.split('function showView')[1].split('\n}')[0] + '\n}';
const run = (index, name, review) => { let moved = 0; const last = {state: {next: {index}}};
  new Function('$','document','last','draft','autoMove','name','let review = ' + review + ';' + code + ';showView(name);')
    (() => ({setAttribute() {}}), {querySelectorAll: () => []}, last, {actions: ['A','B']}, () => moved++, name); return moved; };
console.log(JSON.stringify([run(2,'draft','{}'), run(1,'draft','{}'), run(2,'review','{}'), run(2,'draft','null')]));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [1, 0, 0, 0])   # not on an outdated answer, not while reviewing

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_review_arrow_keys_are_scoped(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const source = '$("review").addEventListener("keydown"' + h.split('$("review").addEventListener("keydown"')[1].split('// Coach\'s own notes')[0];
let handler, prevented = 0, steps = []; const review = {step: 4};
new Function('$','review','goReview',source)(()=>({addEventListener:(name,fn)=>handler=fn}),review,n=>steps.push(n));
const run = (key, input=false, ctrlKey=false) => handler({key,ctrlKey,target:{closest:()=>input},preventDefault:()=>prevented++});
run('ArrowLeft'); run('ArrowRight'); run('ArrowLeft',true); run('ArrowRight',false,true); run('Enter');
console.log(JSON.stringify([steps,prevented]));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [[3, 5], 2])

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
