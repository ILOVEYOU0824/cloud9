import json
from html.parser import HTMLParser
import pathlib
import shutil
import subprocess
import unittest

PAGE = pathlib.Path(__file__).resolve().parents[1] / "web" / "index.html"

PLAN_FIXTURE = r"""
const meta = {positions:['TOP','MID'], teams:[{name:'T1'},{name:'C9'},{name:'TL'}],
  pro_players:{TOP:['TopSub'], MID:['MidSub']}};
const keys = Object.fromEntries(['Ban1','Ban2','Ban3','Ban4','Ban5','Ban6','Pick1',
  'Pick2','Lock1','Lock2','Hist1','Hist2'].map(k => [k, {}]));
const draft = () => ({first:'blue', actions:[], locked:[], teams:{blue:'T1',red:'C9'},
  roles:{blue:{},red:{}}, goals:{blue:'',red:''}, subs:{blue:{},red:{}}});
const bans = () => ({blue:[],red:[]});
const storage = (initial=null) => ({raw:initial, getItem(k) { if (k !== 'fdp-plans') throw Error(k); return this.raw; },
  setItem(k,v) { if (k !== 'fdp-plans') throw Error(k); this.raw=v; }});
const code = f => { try { f(); return null; } catch (e) { return e.code; } };
"""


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
                 "const chooseCode = 'function choose(key)' + h.split('function choose(key)')[1].split('// The one reason')[0];"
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
    def test_a_lost_connection_keeps_the_draft_and_tries_again(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const cut = (a, b) => a + h.split(a)[1].split(b)[0];
const nodes = {}, $ = id => nodes[id] ||= {textContent: ''}, timers = []; let updates = 0;
const f = new Function('$','fill','el','t','fetch','LANG','setTimeout','update','document','META',
  'let last = {state:{next:{}}}, pending = 1; const draft = {actions:["A"],locked:[]};'
  + cut('async function api(', 'function renderStatus') + cut('function draftFailed(', 'function choose(') + cut('function choose(', '// Keyboard only') + '}'
  + ';return {api, draftFailed, choose, draft, newer: () => pending++, last: () => last};')
  ($, (n, ...c) => n.children = c, (tag, attrs) => ({tag, attrs}), (k, e) => e, async () => { throw new TypeError('Failed to fetch'); }, 'en',
   (fn, ms) => timers.push([fn, ms]), () => updates++, {activeElement: null}, {order: []});
(async () => {
  const e = await f.api('/api/draft', {}).catch(x => x);
  f.draftFailed(e, 1); f.choose('B');
  const retry = $('advice').children[1].attrs.on.click; retry();
  timers[0][0](); const tried = updates; f.newer(); timers[0][0]();
  f.draftFailed(new Error('bad draft'), 2);
  console.log(JSON.stringify([e.offline, /Lost the connection/.test(e.message), f.last(), f.draft.actions, tried, updates, timers.length, $('draft-error').textContent]));
})().catch(e => { console.error(e); process.exitCode = 1; });
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [True, True, None, ["A"], 2, 2, 1, "bad draft"])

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
        self.assertEqual(labels, [f"Ban phase 1 · {i}/6" for i in range(1, 7)] + ["First pick", "Back-to-back picks · 1/2", "Back-to-back picks · 2/2",
                         "Back-to-back picks · 1/2", "Back-to-back picks · 2/2", "Last pick before ban phase 2"] + [f"Ban phase 2 · {i}/4" for i in range(1, 5)]
                         + ["Fourth pick", "Back-to-back picks · 1/2", "Back-to-back picks · 2/2", "Last pick"])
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

    def run_plan_js(self, body):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const start = '// plan helpers', end = '// end plan helpers';
if (!h.includes(start) || !h.includes(end) || h.indexOf(end) < h.indexOf(start)) throw Error('missing plan helper markers');
const code = h.split(start)[1].split(end)[0];
const run = new Function(code + '\nreturn async function() {\n' + process.argv[2] + '\n};')();
const timer = setTimeout(() => { console.error('plan test timed out'); process.exitCode = 1; }, 5000);
run().then(result => console.log(JSON.stringify(result))).catch(e => { console.error(e); process.exitCode = 1; }).finally(() => clearTimeout(timer));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE), body], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_best_requires_finished_results_and_one_point_lead(self):
        got = self.run_plan_js(r"""
const ok = {status:'ok'}, err = {status:'error'};
const a={finished:true,win:.61}, b={finished:true,win:.60}, unfinished={finished:false,win:.9};
return [planBestFinished([a,b,unfinished],[ok,ok,ok],3),
  planBestFinished([a,{finished:true,win:.605},unfinished],[ok,ok,ok],3),
  planBestFinished([a,b,unfinished],[ok,ok,err],3),
  planBestFinished([a,b,unfinished],[ok,ok,ok],2),
  planBestFinished([a,unfinished],[ok,ok],3)];
""")
        self.assertEqual(got, [0.61, None, None, None, None])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_cleans_unknown_keys_and_obsolete_goals(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const d=draft(); d.actions=['Ban1','constructor']; d.goals.blue='obsolete';
meta.goals=[{key:'valid'}];
const clean=cleanPlanDraft(planSnapshot('Old',d,bans()).draft,meta,keys);
const historical=bans(); historical.blue=[['constructor']]; d.actions=['Ban1'];
return {actions:clean.actions,goal:clean.goals.blue,
  request:code(()=>planRequest(planSnapshot('Old',{...d,actions:['Ban1','constructor']},bans()),meta,keys)),
  historical:code(()=>planRequest(planSnapshot('Old',d,historical),meta,keys))};
""")
        self.assertEqual(got, {"actions": ["Ban1"], "goal": "", "request": "invalid-plan", "historical": "unknown-series-ban"})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_replacement_is_atomic_and_does_not_replace_broken_entry(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const s=storage(), d=draft(); planSave(s,'Plan A',d,bans());
d.actions=['Ban2']; planSave(s,'plan a',d,bans(),true);
const after=planRead(s);
const broken={name:'broken',draft:{teams:d.teams}};
s.setItem(PLAN_KEY,JSON.stringify([broken]));
const rejected=code(()=>planSave(s,'broken',d,bans(),true));
return {after,rejected,retained:planRead(s)};
""")
        self.assertEqual(len(got["after"]), 1)
        self.assertEqual(got["after"][0]["draft"]["actions"], ["Ban2"])
        self.assertEqual(got["rejected"], "invalid-plan")
        self.assertEqual(got["retained"][0]["name"], "broken")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_comparison_view_renders_with_real_helpers(self):
        check = r"""
const h=require('fs').readFileSync(process.argv[1],'utf8');
const helpers=h.split('// plan helpers')[1].split('// end plan helpers')[0];
const moves='function planMoves(p) {'+h.split('function planMoves(p) {')[1].split('\nconst planKnown')[0];
const render='function renderPlanComparison() {'+h.split('function renderPlanComparison() {')[1].split('\n$("save-plan")')[0];
const setup=`
const META={order:[['F','pick'],['S','pick']],positions:['TOP'],comfort_min:3,pro:{games:5},matches:10};
const draft={locked:[]}, byKey={A:{},B:{}};
const p={name:'Plan A',draft:{teams:{blue:'T1',red:'Cloud9'},first:'blue',actions:['A','B']}};
const response={state:{blue_bans:[],red_bans:[],blue_picks:['A'],red_picks:['B']},blue_win:.6,
  roles:{blue:{A:'TOP'},red:{B:'TOP'}},plan:{blue:{},red:{}},comp:{blue:{},red:{}},players:{}};
const comparison={plans:[p,p],team:'Cloud9',results:[{status:'ok',value:response},{status:'ok',value:response}]};
const document={activeElement:null}; let output;
const dialog={contains:()=>false}; const body={querySelector:()=>null};
const $=(id)=>id==='plan-compare'?dialog:body;
const el=(tag,attrs,...kids)=>({tag,attrs,kids}); const fill=(node,...kids)=>{output=kids};
const t=(ko,en)=>en, sideKo=(s)=>s, posKo=(p)=>p, ko=(k)=>k, champIcon=(k)=>k, pct=(x)=>String(x);
const planKnown=(k)=>Object.prototype.hasOwnProperty.call(byKey,k);
const nG=(n,w)=>n+' '+w, planLockText=(p,c)=>c.join();
`;
const result=new Function(helpers+setup+moves+render+`;renderPlanComparison();
  const normal=JSON.stringify(output);
  comparison.plans.push(p); comparison.results.push({status:'error'}); renderPlanComparison();
  return JSON.stringify({normal,failed:JSON.stringify(output)});`)();
console.log(result);
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertIn("Our picks", got["normal"])
        self.assertIn("Cloud9", got["normal"])
        self.assertIn('"0.4"', got["normal"])   # Cloud9 is on red: 1 - 0.6
        self.assertNotIn("Already locked", got["normal"])
        self.assertIn("Retry", got["failed"])
        self.assertGreaterEqual(got["failed"].count("0.4"), 2)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_names_are_per_matchup_and_skip_localized_letters(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const s = storage(), d = draft();
planSave(s,' Plan A ',d,bans());
const swapped = draft(); swapped.teams = {blue:'C9',red:'T1'};
const duplicate = code(() => planSave(s,' pLaN a ',swapped,bans()));
const other = draft(); other.teams = {blue:'T1',red:'TL'};
planSave(s,'PLAN A',other,bans());
planSave(s,'B\uc548',swapped,bans());
const next = [planNextName(planRead(s),d.teams,'en'),planNextName(planRead(s),swapped.teams,'ko')];
const renameCollision = code(() => planRename(s,2,'plan a'));
const renamed = planRename(s,2,'  Alternative  ').name;
const afterRename = planNextName(planRead(s),d.teams,'en');
const alphabet = Array.from({length:26},(_,i) => ({name:'Plan '+String.fromCharCode(65+i),draft:{teams:d.teams}}));
return {duplicate,next,renameCollision,renamed,afterRename,afterZ:planNextName(alphabet,swapped.teams,'en'),
  same:[planSameTeams(d.teams,swapped.teams),planSameTeams(d.teams,other.teams),
    planSameTeams({blue:'T1',red:'T1'},d.teams)],names:planRead(s).map(p=>p.name)};
""")
        self.assertEqual(got, {"duplicate": "name-collision", "next": ["Plan C", "C\uc548"],
            "renameCollision": "name-collision", "renamed": "Alternative", "afterRename": "Plan B",
            "afterZ": "Plan AA", "same": [True, False, False], "names": ["Plan A", "PLAN A", "Alternative"]})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_game_two_snapshot_and_unfinished_request_keep_saved_locks(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const s=storage(), d=draft(), history={blue:[['Hist1'],[]],red:[['Hist2']]};
d.first='red'; d.actions=['Ban1','Ban2','Ban3']; d.locked=['Lock1','Lock2'];
d.roles.blue={Ban1:'TOP'}; d.subs.red={MID:'MidSub'}; d.score=12345;
const p=planSave(s,'Game two',d,history);
d.actions.push('Pick1'); d.locked.push('Pick2'); d.roles.blue.Ban1='MID';
history.blue[0].push('Ban4');
const request=planRequest(p,meta,keys);
request.actions.push('Ban5'); request.locked.push('Ban6'); request.series_bans.blue[0].push('Ban4');
const current=draft(); current.locked=['Pick2']; current.begun=true;
const opened=planOpen(p,current,meta,keys);
return {valid:planValid(p),saved:planRead(s)[0],snapshot:p,requestAgain:planRequest(p,meta,keys),opened,current};
""")
        expected_draft = {"first": "red", "actions": ["Ban1", "Ban2", "Ban3"], "locked": ["Lock1", "Lock2"],
            "teams": {"blue": "T1", "red": "C9"}, "roles": {"blue": {"Ban1": "TOP"}, "red": {}},
            "goals": {"blue": "", "red": ""}, "subs": {"blue": {}, "red": {"MID": "MidSub"}}}
        expected_bans = {"blue": [["Hist1"], []], "red": [["Hist2"]]}
        self.assertTrue(got["valid"])
        self.assertEqual(got["snapshot"], {"name": "Game two", "draft": expected_draft, "series_bans": expected_bans})
        self.assertEqual(got["saved"], got["snapshot"])
        self.assertEqual(got["requestAgain"], {**expected_draft, "series_bans": expected_bans})
        self.assertEqual(got["opened"]["conflicts"], [])
        self.assertEqual(got["opened"]["draft"]["locked"], ["Pick2"])
        self.assertEqual(got["opened"]["draft"]["actions"], expected_draft["actions"])
        self.assertEqual(got["current"]["locked"], ["Pick2"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_open_checks_bans_and_picks_against_current_locks(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const old=draft(); old.actions=['Ban1','Ban2','Ban3','Ban4','Ban5','Ban6','Pick1'];
const p=planSnapshot('Old game',old,bans()), current=draft();
current.teams={blue:'C9',red:'T1'}; current.locked=['Ban1','Pick1','Lock1']; current.begun=true;
const series={wins:{T1:1,C9:0},history:[{winner:'T1'}],game:2};
const before=JSON.stringify({current,series,p});
const conflicts=planOpen(p,current,meta,keys);
const pure=JSON.stringify({current,series,p})===before;
current.locked=['Lock1'];
const opened=planOpen(p,current,meta,keys);
opened.draft.locked.push('Lock2'); opened.draft.actions.push('Pick2');
const mismatch=draft(); mismatch.teams.red='TL';
return {conflicts,pure,opened,current,series,wrong:code(()=>planOpen(p,mismatch,meta,keys)),
  dedup:planLockedConflicts(['Pick1','Ban1','Pick1'],['Ban1','Pick1'])};
""")
        self.assertEqual(got["conflicts"], {"draft": None, "conflicts": ["Ban1", "Pick1"]})
        self.assertTrue(got["pure"])
        self.assertEqual(got["dedup"], ["Pick1", "Ban1"])
        self.assertEqual(got["wrong"], "matchup-mismatch")
        self.assertEqual(got["current"]["locked"], ["Lock1"])
        self.assertEqual(got["current"]["teams"], {"blue": "C9", "red": "T1"})
        self.assertEqual(got["opened"]["draft"]["locked"], ["Lock1", "Lock2"])
        self.assertEqual(got["opened"]["draft"]["teams"], {"blue": "T1", "red": "C9"})
        self.assertTrue(got["opened"]["draft"]["begun"])
        self.assertEqual(got["series"], {"wins": {"T1": 1, "C9": 0}, "history": [{"winner": "T1"}], "game": 2})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_storage_corruption_and_malformed_entries_are_not_discarded(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const s=storage('{'), d=draft();
const badJson=[code(()=>planRead(s)),code(()=>planSave(s,'New',d,bans())),s.raw];
s.raw='{}'; const badFormat=[code(()=>planRead(s)),code(()=>planSave(s,'New',d,bans())),s.raw];
const malformed=[null,{name:'broken',draft:{teams:d.teams}},17]; s.raw=JSON.stringify(malformed);
const invalid=[code(()=>planRemove(s,0)),code(()=>planRename(s,1,'X')),
  code(()=>planSave(s,'Invalid',{...d,locked:['Ban1'],actions:['Ban1']},bans()))];
planSave(s,'New',d,bans()); planRename(s,3,'Renamed'); const renamed=planRead(s);
planRemove(s,3); return {badJson,badFormat,invalid,renamed,after:planRead(s),malformed};
""")
        self.assertEqual(got["badJson"], ["invalid-json", "invalid-json", "{"])
        self.assertEqual(got["badFormat"], ["invalid-format", "invalid-format", "{}"])
        self.assertEqual(got["invalid"], ["invalid-plan"] * 3)
        self.assertEqual(got["renamed"][:3], got["malformed"])
        self.assertEqual(got["renamed"][3]["name"], "Renamed")
        self.assertEqual(got["after"], got["malformed"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_replacement_requires_explicit_consent_and_preserves_other_entries(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const d=draft(), malformed={name:'Broken',draft:{teams:d.teams}}, s=storage(JSON.stringify([malformed]));
planSave(s,'Original',d,bans());
const swapped=draft(); swapped.teams={blue:'C9',red:'T1'}; swapped.actions=['Pick1'];
const duplicate=code(()=>planSave(s,'ORIGINAL',swapped,bans()));
const afterDuplicate=planRead(s);
planSave(s,'ORIGINAL',swapped,bans(),true);
const afterReplace=planRead(s);
const corrupt=code(()=>planSave(s,'Broken',d,bans(),true));
return {duplicate,afterDuplicate,afterReplace,corrupt,afterCorrupt:planRead(s),malformed};
""")
        self.assertEqual(got["duplicate"], "name-collision")
        self.assertEqual(got["afterDuplicate"][1]["draft"]["actions"], [])
        self.assertEqual(got["afterReplace"][0], got["malformed"])
        self.assertEqual(got["afterReplace"][1]["name"], "ORIGINAL")
        self.assertEqual(got["afterReplace"][1]["draft"]["actions"], ["Pick1"])
        self.assertEqual(got["corrupt"], "invalid-plan")
        self.assertEqual(got["afterCorrupt"], got["afterReplace"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_storage_full_and_blocked_writes_report_errors(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const s=storage(), d=draft(); planSave(s,'Original',d,bans()); const before=s.raw;
const fail=name => {s.setItem=()=>{throw Object.assign(new Error('blocked'),{name});};
  return [code(()=>planSave(s,'Another',d,bans())),code(()=>planRename(s,0,'Renamed')),
    code(()=>planRemove(s,0)),s.raw===before];};
const quota=fail('QuotaExceededError'), firefoxQuota=fail('NS_ERROR_DOM_QUOTA_REACHED'), blocked=fail('SecurityError');
const read=code(()=>planRead({getItem(){throw Error('blocked');}}));
return {quota,firefoxQuota,blocked,read};
""")
        self.assertEqual(got["quota"], ["quota", "quota", "quota", True])
        self.assertEqual(got["firefoxQuota"], got["quota"])
        self.assertEqual(got["blocked"], ["storage-write", "storage-write", "storage-write", True])
        self.assertEqual(got["read"], "storage-read")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_request_cleans_unknown_choices_and_preserves_history_phases(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const d=draft(); d.teams.red='Removed team';
d.actions=['Ban1','Unknown','Pick1','Pick2']; d.locked=['Lock1','Gone'];
d.roles={blue:{Ban1:'TOP',Pick1:'TOP',Pick2:'JUNGLE',Unknown:'MID'},red:{Pick1:'MID',Ban2:'TOP'}};
d.subs={blue:{TOP:'TopSub',MID:'Unknown',JUNGLE:'TopSub'},red:{MID:'MidSub'}};
const p=planSnapshot('Clean',d,{blue:[['Hist1'],[]],red:[['Hist2']]});
const before=JSON.stringify(p);
const clean=cleanDraft({},JSON.parse(JSON.stringify(p.draft)),meta,keys);
const badTeam=JSON.parse(JSON.stringify(p)); badTeam.draft.actions=['Ban1','Pick1','Pick2'];
const badChampion=JSON.parse(JSON.stringify(p)); badChampion.draft.teams.red='C9';
const valid=JSON.parse(JSON.stringify(badTeam)); valid.draft.teams.red='C9';
const request=planRequest(valid,meta,keys);
const badHistory=JSON.parse(JSON.stringify(valid)); badHistory.series_bans.blue[0]=['RemovedChampion'];
return {request,clean,unchanged:before===JSON.stringify(p),error:code(()=>planRequest(badHistory,meta,keys)),
  rejected:[code(()=>planRequest(badTeam,meta,keys)),code(()=>planRequest(badChampion,meta,keys)),
    code(()=>planOpen(badTeam,badTeam.draft,meta,keys)),code(()=>planOpen(badChampion,badChampion.draft,meta,keys))]};
""")
        expected = {"first": "blue", "actions": ["Ban1", "Pick1", "Pick2"], "locked": ["Lock1"],
            "teams": {"blue": "T1", "red": ""}, "roles": {"blue": {"Ban1": "TOP"}, "red": {"Pick1": "MID"}},
            "goals": {"blue": "", "red": ""}, "subs": {"blue": {"TOP": "TopSub"}, "red": {}}}
        self.assertEqual(got["clean"], expected)
        self.assertEqual(got["request"], {**expected, "teams": {"blue": "T1", "red": "C9"},
            "subs": {"blue": {"TOP": "TopSub"}, "red": {"MID": "MidSub"}},
            "series_bans": {"blue": [["Hist1"], []], "red": [["Hist2"]]}})
        self.assertTrue(got["unchanged"])
        self.assertEqual(got["error"], "unknown-series-ban")
        self.assertEqual(got["rejected"], ["invalid-plan"] * 4)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_comparisons_are_independent_retryable_and_late_safe(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const p=planSnapshot('Partial',draft(),bans()), calls=[];
const compare=planComparer((path,body)=>new Promise((resolve,reject)=>calls.push({path,body,resolve,reject})));
const a=compare.run('a',p,meta,keys), b=compare.run('b',p,meta,keys), c=compare.run('c',p,meta,keys);
calls[1].reject(Error('offline')); calls[2].resolve('third'); calls[0].resolve('first');
const results=await Promise.all([a,b,c]);
const retry=compare.run('b',p,meta,keys); calls[3].resolve('retried'); const retried=await retry;
const stale=compare.run('a',p,meta,keys), newest=compare.run('a',p,meta,keys);
calls[5].resolve('newest'); calls[4].resolve('old');
const latest=await newest, late=await stale;
const dropped=compare.run('c',p,meta,keys); compare.invalidate('c'); calls[6].reject(Error('late failure'));
const droppedResult=await dropped;
const all=compare.run('b',p,meta,keys); compare.invalidateAll(); calls[7].resolve('late');
return {results:results.map(r=>({status:r.status,value:r.value,error:r.error?.message})),retried,latest,late,
  droppedResult,all:await all,paths:calls.map(x=>x.path),bodies:calls.map(x=>x.body)};
""")
        self.assertEqual(got["results"], [{"status": "ok", "value": "first"},
            {"status": "error", "error": "offline"}, {"status": "ok", "value": "third"}])
        self.assertEqual(got["retried"], {"status": "ok", "value": "retried"})
        self.assertEqual(got["latest"], {"status": "ok", "value": "newest"})
        self.assertEqual([got["late"], got["droppedResult"], got["all"]], [{"status": "stale"}] * 3)
        self.assertEqual(got["paths"], ["/api/draft"] * 8)
        self.assertTrue(all(b["actions"] == [] and b["locked"] == [] and b["series_bans"] == {"blue": [], "red": []}
            for b in got["bodies"]))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_comparison_builds_unfinished_draft_with_missing_details(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const d=draft(); d.first='red'; d.actions=['Ban1','Ban2'];
const p=planSnapshot('Partial',d,bans());
const response={state:{blue_bans:['Ban1'],red_bans:['Ban2'],blue_picks:[],red_picks:[]},
  blue_win:0.25,plan:{matchups:[]}};
return buildPlanComparison(p,response,'C9',[1,2,3,4],3);
""")
        self.assertEqual(got, {"us": "red", "them": "blue", "finished": False, "first": "red",
            "bans": {"us": ["Ban2"], "them": ["Ban1"]}, "picks": {"us": [], "them": []},
            "roles": {}, "win": 0.75, "curve": [], "warnings": [], "hardest": None, "mains": []})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_plan_comparison_uses_saved_side_hardest_lane_and_mains(self):
        got = self.run_plan_js(PLAN_FIXTURE + r"""
const d=draft(); d.first='blue'; d.actions=['Ban1','Ban2','Pick1','Pick2'];
const p=planSnapshot('Complete',d,bans());
const response={state:{blue_bans:['Ban1'],red_bans:['Ban2'],blue_picks:['Pick1'],red_picks:['Pick2']},
  blue_win:0.625, roles:{blue:{Pick1:'TOP'},red:{Pick2:'MID'}},
  plan:{blue:{curve:[0.6,0.5,0.4],lanes:[
    {pos:'TOP',mine:'Pick1',theirs:'Pick2',win:0.7,games:100},
    {pos:'MID',mine:'Pick3',theirs:'Pick4',win:0.3,games:40},
    {pos:'BAD',win:0.1,games:19}]},
    red:{curve:[0.4,0.5,0.6],lanes:[{pos:'MID',mine:'Pick2',theirs:'Pick1',win:0.45,games:80}]}},
  comp:{blue:{identity:'Blue comp',warnings:['Blue warning']},red:{identity:'Red comp',warnings:['Red warning']}},
  players:{blue:{Pick1:{player:'Blue player',games:3},Pick3:{player:'Other',games:2}},
    red:{Pick2:{player:'Red player',games:5}}}};
const before=JSON.stringify({p,response}), order=[1,2,3,4];
const blue=buildPlanComparison(p,response,'T1',order,3), red=buildPlanComparison(p,response,'C9',order,3);
const swapped=JSON.parse(JSON.stringify(p)); swapped.draft.teams={blue:'C9',red:'T1'};
const swappedSide=buildPlanComparison(swapped,response,'T1',order,3);
const missing=buildPlanComparison(p,{...response,blue_win:null},'C9',order,3);
return {blue,red,swappedSide,missing,unchanged:before===JSON.stringify({p,response})};
""")
        blue, red = got["blue"], got["red"]
        self.assertTrue(blue["finished"] and red["finished"] and got["unchanged"])
        self.assertIsNone(got["missing"]["win"])
        self.assertEqual((blue["us"], blue["them"], blue["first"], blue["win"]), ("blue", "red", "blue", 0.625))
        self.assertEqual((red["us"], red["them"], red["win"]), ("red", "blue", 0.375))
        self.assertEqual(red["bans"], {"us": ["Ban2"], "them": ["Ban1"]})
        self.assertEqual(red["picks"], {"us": ["Pick2"], "them": ["Pick1"]})
        self.assertEqual(blue["roles"], {"blue": {"Pick1": "TOP"}, "red": {"Pick2": "MID"}})
        self.assertEqual((blue["curve"], blue["identity"], blue["warnings"]), ([0.6, 0.5, 0.4], "Blue comp", ["Blue warning"]))
        self.assertEqual((red["curve"], red["identity"], red["warnings"]), ([0.4, 0.5, 0.6], "Red comp", ["Red warning"]))
        self.assertEqual(blue["hardest"], {"pos": "MID", "mine": "Pick3", "theirs": "Pick4", "win": 0.3, "games": 40})
        self.assertEqual(red["hardest"], {"pos": "MID", "mine": "Pick2", "theirs": "Pick1", "win": 0.45, "games": 80})
        self.assertEqual(blue["mains"], [{"key": "Pick1", "player": "Blue player", "games": 3}])
        self.assertEqual(red["mains"], [{"key": "Pick2", "player": "Red player", "games": 5}])
        self.assertEqual(got["swappedSide"], red)

    def run_prep_js(self, body):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const start = '// match prep helpers', end = '// end match prep helpers';
if (!h.includes(start) || !h.includes(end) || h.indexOf(end) < h.indexOf(start)) throw Error('missing match prep helper markers');
const code = h.split(start)[1].split(end)[0];
const run = new Function(code + '\nreturn async function() {\n' + process.argv[2] + '\n};')();
const timer = setTimeout(() => { console.error('match prep test timed out'); process.exitCode = 1; }, 5000);
run().then(result => console.log(JSON.stringify(result))).catch(e => { console.error(e); process.exitCode = 1; }).finally(() => clearTimeout(timer));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE), body], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_page_script_parses_and_render_uses_text_nodes(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
new Function(h.split('<script>')[1].split('</script>')[0]);
const helpers = h.split('// match prep helpers')[1].split('// end match prep helpers')[0];
const render = 'function renderPrepSheet' + h.split('function renderPrepSheet')[1].split('function memoBox')[0];
const run = new Function('lang', `
const t = (ko,en) => lang === 'ko' ? ko : en;
const META = {positions:['TOP'],comfort_min:3,pro:{games:2},matches:2};
const output = {}, $ = id => id === 'best-of' ? {value:'3'} : output;
const el = (tag,attrs={},...children) => ({tag,attrs,children:children.flat(Infinity).filter(x=>x!=null)});
const fill = (node,...children) => {node.children=children;};
const nG = (n,w='game') => n+' '+w+(n===1?'':'s');
const ko = x => x, posKo = x => x, sideKo = x => x, logo = x => el('span',{text:x});
const teamOf = n => ({roster:{TOP:n+' player'}}), memos = () => ({Red:'<img onerror=alert(1)>'});
const startOf = () => null, startTxt = () => '', briefPoints = () => [];
const pct = n => n + '%';
const recNote = () => "ranked", champIcon = x => el("icon",{text:x});
${helpers}\n${render}
const before = {blue_win:.6,strength:{used:false},pools:{red:[],blue:[]},duels:[],macro:{},scrims:['SECRET_SCRIM']};
const body = {teams:{blue:'Blue',red:'Red'},subs:{blue:{},red:{}},first:'red',locked:[]};
renderPrepSheet({before,ban:{meta:{until:'2026-01-02',league:'LCS'},rows:[{key:'Ban'}]},pick:null,bans:null},body,'blue');
return output;`);
console.log(JSON.stringify([run('ko'),run('en')]));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        ko, en = json.loads(r.stdout)
        self.assertNotIn("SECRET_SCRIM", r.stdout)
        self.assertIn("Blue player", r.stdout)
        self.assertIn("Red player", r.stdout)
        self.assertIn("No candidates shown", json.dumps(en))
        self.assertIn("LCS data through 2026-01-02", r.stdout)
        self.assertIn("<img onerror=alert(1)>", r.stdout)
        self.assertNotIn('"tag":"img"', r.stdout)
        self.assertTrue(ko["children"] and en["children"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_bans_follow_turn_order_dedupe_and_locks(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','pick']];
const targets = ['locked','A','shared','B','C','D'].map(key => ({key}));
const likely = ['locked','shared','A','X','Y','Z'].map(key => ({key}));
return ['blue','red'].flatMap(first => ['blue','red'].map(us => ({first, us,
  bans: choosePrepBans(order, first, us, targets, likely, ['locked'])})));
""")
        for case in got:
            first, us = case["first"], case["us"]
            them = "red" if us == "blue" else "blue"
            sides = [first, "red" if first == "blue" else "blue"] * 3
            keys = ["A", "shared", "B", "X", "C", "Y"] if first == us else ["shared", "A", "X", "B", "Y", "C"]
            self.assertEqual(case["bans"], [{"side": s, "key": k} for s, k in zip(sides, keys)])
            self.assertEqual(sum(b["side"] == us for b in case["bans"]), 3)
            self.assertEqual(sum(b["side"] == them for b in case["bans"]), 3)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_bans_return_null_when_one_side_runs_out(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','ban'],['S','ban']];
const rows = keys => keys.map(key => ({key}));
return [choosePrepBans(order, 'blue', 'blue', rows(['A','B','C']), rows(['A','B','X']), []),
  choosePrepBans(order, 'red', 'blue', rows(['A','B','C']), rows(['X','Y','Z']), ['C'])];
""")
        self.assertEqual(got, [None, None])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_bans_use_the_supplied_order(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['F','ban'],['S','ban'],['S','ban'],['S','ban'],['F','ban']];
const rows = keys => keys.map(key => ({key}));
return choosePrepBans(order,'red','blue',rows(['A','B','C','D']),rows(['A','X','Y','Z']),[]);
""")
        self.assertEqual(got, [{"side": "red", "key": "A"}, {"side": "red", "key": "X"},
            {"side": "blue", "key": "B"}, {"side": "blue", "key": "C"}, {"side": "blue", "key": "D"},
            {"side": "red", "key": "Y"}])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_data_sanitizes_and_uses_our_side_records(self):
        got = self.run_prep_js(r"""
const champ = (key,games,wins) => ({key,games,wins,scrim:'SECRET_CHAMP',recent:999});
const row = (pos,player,open,solo) => ({pos,player,open,solo,scrim:'SECRET_POOL'});
const d = {scrims:['SECRET_DRAFT'], pools: {
  blue: [row('TOP','BlueTop',[champ('Lock',9,8),champ('B1',3,2),champ('B2',4,1),champ('B3',5,4),champ('B4',6,3)], [champ('BS',20,10)]),
         row('JUNGLE','BlueJg',[champ('Lock',6,4),champ('Thin',2,1)],
             [champ('Lock',20,10),champ('SJ',15,9),champ('SJ2',12,6),champ('SJ3',10,5),champ('SJ4',9,4)]),
         row('MIDDLE','BlueMid',[],[])],
  red: [row('TOP','RedTop',[champ('R1',5,3)],[champ('RS',12,7)]),
        row('JUNGLE','RedJg',[],[champ('RJ',8,3)]), row('MIDDLE','RedMid',[],[])]},
  duels: [{pos:'TOP',blue:'BlueTop',red:'RedTop',games:7,wins:5,box:{scrim:'SECRET_DUEL'}},
          {pos:'JUNGLE',blue:'BlueJg',red:'RedJg',games:4,wins:1,scrim:'SECRET_DUEL'},
          {pos:'MIDDLE',blue:'BlueMid',red:'RedMid',games:2,wins:0}]};
const ban = {action:'ban',scrim:'SECRET_ADVICE',rows:[{key:'Lock',player:{name:'Hidden',games:9}},
  {key:'Ban',player:{name:'Enemy',games:6,solo:[30,20],scrim:'SECRET_PLAYER'},scrim:'SECRET_ROW'}, {key:'Ban2'}]};
const pick = {action:'pick',rows:[{key:'Pick',player:{name:'Ours',games:3,vs:{scrim:'SECRET_VS'}}},{key:'Lock',player:null},{key:'Pick2',player:null}]};
return ['blue','red'].map(us => buildPrepData(d,ban,pick,['TOP','JUNGLE','MIDDLE'],us,['Lock'],3,'note'));
""")
        common = {
            "bans": [{"key": "Ban", "player": {"name": "Enemy", "games": 6}}, {"key": "Ban2", "player": None}],
            "picks": [{"key": "Pick", "player": {"name": "Ours", "games": 3}}, {"key": "Pick2", "player": None}],
            "locks": ["Lock"], "note": {"text": "note", "cut": False},
        }
        self.assertEqual(got[0], {**common, "players": [
            {"pos": "TOP", "player": "RedTop", "source": "pro", "champions": [{"key": "R1", "games": 5, "wins": 3}],
             "opponent": "BlueTop", "duel": {"games": 7, "wins": 5}},
            {"pos": "JUNGLE", "player": "RedJg", "source": "solo", "champions": [{"key": "RJ", "games": 8, "wins": 3}],
             "opponent": "BlueJg", "duel": {"games": 4, "wins": 1}},
            {"pos": "MIDDLE", "player": "RedMid", "source": "few", "champions": [], "opponent": "BlueMid", "duel": {"games": 2, "wins": 0}},
        ]})
        self.assertEqual(got[1], {**common, "players": [
            {"pos": "TOP", "player": "BlueTop", "source": "pro", "champions": [
                {"key": "B1", "games": 3, "wins": 2}, {"key": "B2", "games": 4, "wins": 1}, {"key": "B3", "games": 5, "wins": 4}],
             "opponent": "RedTop", "duel": {"games": 7, "wins": 2}},
            {"pos": "JUNGLE", "player": "BlueJg", "source": "solo", "champions": [
                {"key": "SJ", "games": 15, "wins": 9}, {"key": "SJ2", "games": 12, "wins": 6}, {"key": "SJ3", "games": 10, "wins": 5}],
             "opponent": "RedJg", "duel": {"games": 4, "wins": 3}},
            {"pos": "MIDDLE", "player": "BlueMid", "source": "few", "champions": [], "opponent": "RedMid", "duel": {"games": 2, "wins": 2}},
        ]})
        self.assertNotIn("SECRET_", json.dumps(got))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_prep_data_without_pro_records(self):
        got = self.run_prep_js(r"""
const d = {pools:{red:[{pos:'TOP',player:'Rookie',open:[],solo:[{key:'Solo',games:11,wins:6}]}],blue:[]},duels:[]};
return buildPrepData(d,{rows:[]},{rows:[]},['TOP'],'blue',[],3,'');
""")
        self.assertEqual(got, {"bans": [], "picks": [], "players": [{"pos": "TOP", "player": "Rookie", "source": "solo",
            "champions": [{"key": "Solo", "games": 11, "wins": 6}], "opponent": "", "duel": None}], "locks": [], "note": {"text": "", "cut": False}})
        got = self.run_prep_js("return [prepNote('a\\n'.repeat(14)), prepNote('a\\n'.repeat(15)), prepNote('b'.repeat(701))].map(n => [n.text.length, n.cut]);")
        self.assertEqual(got, [[27, False], [27, True], [700, True]])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_load_prep_assumes_their_first_pick_when_they_draft_first(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','pick']];
const out = [];
for (const first of ['blue','red']) for (const us of ['blue','red']) {
  const calls = [], them = us === 'blue' ? 'red' : 'blue';
  const body = {first,actions:[],locked:['Lock'],teams:{blue:'Blue',red:'Red'},roles:{blue:{},red:{}}};
  const request = async (path, b) => {
    calls.push({path,body:JSON.parse(JSON.stringify(b))});
    const rows = keys => keys.map(key => ({key}));
    return {first:b.first,stage:b.actions.length ? 'pick' : 'before',
      advice:{action:b.actions.length ? 'pick' : 'ban',rows:rows(b.actions.length ? ['Pick' + b.actions.length] : ['Lock','A','B','C','D'])},
      predict:{side:b.first,rows:rows(b.actions.length ? ['Theirs','Other'] : ['Lock','X','Y','Z','W'])}};
  };
  const result = await loadPrep(request,body,order,us,() => true);
  out.push({first,us,them,calls,result,original:body});
}
return out;
""")
        for case in got:
            first, us = case["first"], case["us"]
            before_calls = [c for c in case["calls"] if not c["body"]["actions"]]
            pick_calls = [c for c in case["calls"] if c["body"]["actions"]]
            self.assertEqual({c["body"]["first"] for c in before_calls}, {"blue", "red"})
            self.assertTrue(all(c["path"] == "/api/draft" for c in case["calls"]))
            expected_bans = [{"side": side, "key": ("ABC" if side == us else "XYZ")[i // 2]}
                             for i, side in enumerate([first, "red" if first == "blue" else "blue"] * 3)]
            self.assertEqual(case["result"]["bans"], expected_bans)
            self.assertEqual(case["result"]["before"]["first"], first)
            self.assertEqual(case["result"]["before"]["stage"], "before")
            pick_body, keys = pick_calls[-1]["body"], [b["key"] for b in expected_bans]
            self.assertEqual({c["body"]["first"] for c in pick_calls}, {first})
            self.assertEqual([c["body"]["actions"] for c in pick_calls], [keys] if first == us else [keys, keys + ["Theirs"]])
            self.assertEqual(case["result"].get("theirPick"), None if first == us else "Theirs")
            self.assertEqual(pick_body["locked"], ["Lock"])
            self.assertEqual(pick_body["teams"], {"blue": "Blue", "red": "Red"})
            self.assertEqual(case["original"]["actions"], [])
            self.assertEqual(case["result"]["ban"]["rows"][1]["key"], "A")
            self.assertEqual(case["result"]["pick"]["rows"][0]["key"], "Pick6" if first == us else "Pick7")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_load_prep_drops_stale_responses_and_propagates_failures(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','pick']];
const body = {first:'blue',actions:[],locked:[],teams:{blue:'A',red:'B'},roles:{blue:{},red:{}}};
const response = b => ({first:b.first,advice:{rows:['A','B','C'].map(key => ({key}))},
  predict:{rows:['X','Y','Z'].map(key => ({key}))}});
async function stale(stage) {
  let release, reached, current = true, count = 0, held = false;
  const waiting = new Promise(resolve => reached = resolve);
  const request = (path,b) => { count++; if (!held && (b.actions.length ? 'pick' : 'before') === stage) {
    held = true;
    return new Promise(resolve => { release = () => resolve(response(b)); reached(); });
  } return Promise.resolve(response(b)); };
  const pending = loadPrep(request,body,order,'blue',() => current);
  await waiting; current = false; release();
  return {result:await pending,count};
}
async function failure(stage) {
  const request = async (path,b) => { if ((b.actions.length ? 'pick' : 'before') === stage) throw Error('network-' + stage); return response(b); };
  try { await loadPrep(request,body,order,'blue',() => true); return 'not thrown'; } catch (e) { return e.message; }
}
return {before:await stale('before'),pick:await stale('pick'),failBefore:await failure('before'),failPick:await failure('pick')};
""")
        self.assertIsNone(got["before"]["result"])
        self.assertIsNone(got["pick"]["result"])
        self.assertEqual(got["failBefore"], "network-before")
        self.assertEqual(got["failPick"], "network-pick")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_load_prep_without_pro_prediction_omits_pick(self):
        got = self.run_prep_js(r"""
const order = [['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','ban'],['S','ban'],['F','pick']];
const body = {first:'red',actions:[],locked:[]}, calls = [];
const request = async (path,b) => { calls.push({path,body:b}); return {first:b.first,advice:{rows:[{key:'A'},{key:'B'},{key:'C'}]},predict:null}; };
return {result:await loadPrep(request,body,order,'blue',() => true),calls};
""")
        self.assertEqual(got["result"]["before"]["first"], "red")
        self.assertIsNone(got["result"]["bans"])
        self.assertIsNone(got["result"]["pick"])
        self.assertEqual({call["body"]["first"] for call in got["calls"]}, {"blue", "red"})
        self.assertTrue(all(call["body"]["actions"] == [] for call in got["calls"]))

    def run_scrim_js(self, body):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
if (!h.includes('// scrim helpers') || !h.includes('// end scrim helpers')) throw Error('missing scrim helper markers');
const code = h.split('// scrim helpers')[1].split('// end scrim helpers')[0];
const champions = {'아리':'Ahri', 'ahri':'Ahri', '아지르':'Azir', 'azir':'Azir', 'vi':'Vi', '바이':'Vi'};
const resolveChampion = s => champions[s.trim().toLowerCase()];
const players = ['Faker', 'Oner', 'A, B', 'Quote "Q"'];
const f = new Function('players', 'resolveChampion', code + process.argv[2]);
console.log(JSON.stringify(f(players, resolveChampion)));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE), body], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_csv_korean_headers_quotes_and_lines(self):
        got = self.run_scrim_js(r'''
return parseScrims('\ufeff날짜,선수,챔피언,결과,상대 챔피언\r\n\r\n2024.2.29," A, B ","아리",승,아지르\r\n2024-3-1,"Quote ""Q""",Vi,LOSS,\r\n', players, resolveChampion);
''')
        self.assertEqual(got, {"read": 2, "rows": [
            {"date": "2024-02-29", "player": "A, B", "champion": "Ahri", "result": "win", "opponent": "Azir"},
            {"date": "2024-03-01", "player": 'Quote "Q"', "champion": "Vi", "result": "loss", "opponent": ""},
        ], "errors": [], "ignored": []})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_reordered_tsv_semicolon_headerless_and_results(self):
        got = self.run_scrim_js(r"""
const parse = s => parseScrims(s, players, resolveChampion);
return [parse('Result\tChampion\tDate\tPlayer\tOpponent\r\nW\tAhri\t2024-1-2\tfaker\tVi\r\nL\tAzir\t2024-1-3\tONER\t'),
  parse('player;result;date;champion\nFaker;1;2024-01-04;Ahri\nOner;0;2024-01-05;Vi'),
  parse('2024-01-06,Faker,Ahri,win\n2024-01-07,Oner,Vi,패')];
""")
        self.assertEqual([x["read"] for x in got], [2, 2, 2])
        self.assertTrue(all(not x["errors"] for x in got))
        self.assertEqual([[r["result"] for r in x["rows"]] for x in got], [["win", "loss"]] * 3)
        self.assertEqual([r["player"] for r in got[0]["rows"]], ["Faker", "Oner"])
        self.assertEqual(got[0]["rows"][0], {"date": "2024-01-02", "player": "Faker", "champion": "Ahri", "result": "win", "opponent": "Vi"})
        self.assertEqual(got[1]["rows"][0]["opponent"], "")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_validation_reports_all_reasons_and_source_lines(self):
        got = self.run_scrim_js(r"""
return parseScrims('date,player,champion,result,opponent\n\n2023-02-29,Unknown,Nope,draw,Wrong\n02/03/2024,Faker,Ahri,W,\n2024-13-01,Faker,Ahri,W,\n2024-01-02,Faker,Ahri,W,Vi,extra\n2024-01-03,"Faker"oops,Ahri,W,\n2024-01-04,Faker,Ahri,W,', players, resolveChampion);
""")
        self.assertEqual(got["read"], 6)
        self.assertEqual([e["line"] for e in got["errors"]], [3, 4, 5, 6, 7])
        self.assertEqual(set(got["errors"][0]["reasons"]), {"date", "player", "champion", "result", "opponent"})
        self.assertIn("date", got["errors"][1]["reasons"])
        self.assertIn("date", got["errors"][2]["reasons"])
        self.assertIn("format", got["errors"][3]["reasons"])
        self.assertIn("format", got["errors"][4]["reasons"])
        self.assertEqual(got["rows"], [{"date": "2024-01-04", "player": "Faker", "champion": "Ahri", "result": "win", "opponent": ""}])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_dates_are_unambiguous_and_required(self):
        got = self.run_scrim_js(r"""
return parseScrims('2026-12-20,Faker,Ahri,W\n2026.12.20,Faker,Ahri,W\n12/20/2026,Faker,Ahri,W\n2026. 12. 20.,Faker,Ahri,W\n2026/12/20,Faker,Ahri,승리\n,Faker,Ahri,W\n01/02/2026,Faker,Ahri,W', players, resolveChampion);
""")
        self.assertEqual([r["date"] for r in got["rows"]], ["2026-12-20"] * 5)
        self.assertEqual(got["errors"], [{"line": 6, "reasons": ["date"]}, {"line": 7, "reasons": ["date"]}])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_invalid_headers_and_ambiguous_players(self):
        got = self.run_scrim_js(r"""
return [parseScrims('date,player,champion\n2024-01-01,Faker,Ahri', players, resolveChampion),
  parseScrims('date,player,player,champion,result\n2024-01-01,Faker,Oner,Ahri,W', players, resolveChampion),
  parseScrims('2024-01-01,faker,Ahri,W', ['Faker','FAKER'], resolveChampion),
  parseScrims('date,player,champion,result,notes\n2024-01-01,Faker,Ahri,W,good lane,,', players, resolveChampion)];
""")
        for result in got[:2]:
            self.assertEqual(result["rows"], [])
            self.assertEqual(result["errors"][0], {"line": 1, "reasons": ["header"]})
        self.assertEqual(got[2]["rows"], [])
        self.assertIn("player", got[2]["errors"][0]["reasons"])
        self.assertEqual((len(got[3]["rows"]), got[3]["errors"], got[3]["ignored"]), (1, [], ["notes"]))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_multiset_merge_and_counts(self):
        got = self.run_scrim_js(r"""
const parse = s => parseScrims(s, players, resolveChampion).rows;
const a = parse('2024-01-01,Faker,Ahri,W\n2024-01-01,faker,Ahri,W');
const b = parse('2024-01-01,FAKER,Ahri,W\n2024-01-01,Faker,Ahri,W\n2024-01-01,Faker,Ahri,W\n2024-01-02,Faker,Ahri,L\n2024-01-03,Oner,Vi,W');
const before = JSON.stringify([a,b]), merged = mergeScrims(a,b), again = mergeScrims(merged,b);
return {merged, again, counts: scrimCounts(again), unchanged: before === JSON.stringify([a,b]), empty: scrimCounts([])};
""")
        self.assertEqual(len(got["merged"]), 5)
        self.assertEqual(got["again"], got["merged"])
        self.assertTrue(got["unchanged"])
        self.assertEqual(got["empty"], [])
        self.assertEqual(got["counts"], [
            {"player": "Faker", "champion": "Ahri", "games": 4, "wins": 3, "losses": 1},
            {"player": "Oner", "champion": "Vi", "games": 1, "wins": 1, "losses": 0},
        ])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_decode_utf8_and_cp949(self):
        cp949 = list("날짜,선수,챔피언,결과\n2024-01-01,Faker,아리,승".encode("cp949"))
        text = self.run_scrim_js("return [decodeScrim(new TextEncoder().encode('한글 UTF-8')), decodeScrim(Uint8Array.from(" + json.dumps(cp949) + "))];")
        self.assertEqual(text, ["한글 UTF-8", "날짜,선수,챔피언,결과\n2024-01-01,Faker,아리,승"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_storage_is_team_isolated_and_handles_corruption_and_quota(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const code = h.split('// scrim helpers')[1].split('// end scrim helpers')[0];
const store = {}, localStorage = {getItem: k => store[k] ?? null, setItem: (k,v) => { if (localStorage.full) throw Error('quota'); store[k] = v; }};
const f = new Function('localStorage', code + ';return {scrimRead,scrimWrite};')(localStorage);
const row = {date:'2024-01-01',player:'Faker',champion:'Ahri',result:'win',opponent:''};
const other = {...row,player:'Oner',champion:'Vi'};
const writes = [f.scrimWrite('T1',[row]), f.scrimWrite('C9',[other])];
const before = [f.scrimRead('T1'),f.scrimRead('C9'),f.scrimRead('missing')];
store['fdp-scrims:bad'] = '{'; store['fdp-scrims:wrong'] = '{"rows":[]}'; store['fdp-scrims:malformed'] = '[null]';
const corrupt = ['bad','wrong','malformed'].map(f.scrimRead);
localStorage.full = true; const full = f.scrimWrite('T1',[other]);
console.log(JSON.stringify({writes,before,corrupt,full,after:f.scrimRead('T1'),keys:Object.keys(store)}));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        row = {"date": "2024-01-01", "player": "Faker", "champion": "Ahri", "result": "win", "opponent": ""}
        other = {**row, "player": "Oner", "champion": "Vi"}
        self.assertEqual(got["writes"], [True, True])
        self.assertEqual(got["before"], [[row], [other], []])
        self.assertEqual(got["corrupt"], [[], [], []])
        self.assertFalse(got["full"])
        self.assertEqual(got["after"], [row])
        self.assertIn("fdp-scrims:T1", got["keys"])
        self.assertIn("fdp-scrims:C9", got["keys"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_team_display_import_and_draft_record(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const helpers = h.split('// scrim helpers')[1].split('// end scrim helpers')[0];
const ui = 'function scrimPickLine' + h.split('function scrimPickLine')[1].split('async function openTeam')[0];
const store = {}, localStorage = {getItem:k=>store[k] ?? null,setItem:(k,v)=>{if(localStorage.full) throw Error('quota'); store[k]=v;}};
const all = node => [node,...(node.children || []).flatMap(x=>typeof x === 'object' && x ? all(x) : [])];
const el = (tag, attrs={}, ...children) => {
  const node = {tag,...attrs,children:children.flat(Infinity).filter(x=>x!=null),handlers:attrs.on || {},
    addEventListener(name,fn){this.handlers[name]=fn;},querySelector(tag){return all(this).find(x=>x.tag===tag);},focus(){}};
  return node;
};
const fill = (node,...children) => {node.children=children.flat(Infinity).filter(x=>x!=null);};
const f = new Function('localStorage','el','fill','t','ko','resolve','nG',helpers+ui+'return {scrimSection,scrimPickLine,scrimRead,scrimWrite};')
  (localStorage,el,fill,(k,e)=>e,x=>x,s=>({Ahri:'Ahri',Vi:'Vi'})[s],(n,w='game')=>n+' '+w+'s');
const row = {date:'2024-01-01',player:'Faker',champion:'Ahri',result:'win',opponent:''};
f.scrimWrite('C9',[{...row,player:'Oner',champion:'Vi'}]);
const section = f.scrimSection('T1',['Faker']), find = text => all(section).find(x=>x.text===text);
const input = all(section).find(x=>x.id==='scrim-paste'), save = find('Save these rows');
const preview = () => find('Preview').handlers.click();
input.value = '2024-01-01,Faker,Ahri,W\n2024-01-01,Faker,Ahri,W\n2024-01-02,Faker,Ahri,L'; preview();
const firstPreview = !!find('3 of 3 rows understood, 3 new.') && !save.disabled;
save.handlers.click(); const display = !!find('Faker · Ahri · 3 games, 2W 1L');
const line = f.scrimPickLine('T1','faker','Ahri');
const missing = [f.scrimPickLine('T1','Faker','Vi'),f.scrimPickLine('C9','Faker','Ahri')];
preview(); const duplicate = !!find('3 of 3 rows understood, 0 new.'); save.handlers.click();
const size = f.scrimRead('T1').length;
input.value = '2024-01-03,Faker,Ahri,W'; input.handlers.input(); preview(); localStorage.full = true; save.handlers.click();
const quota = all(section).some(x=>x.textContent === 'Could not save: browser storage is full or blocked.');
const unchanged = f.scrimRead('T1').length; localStorage.full = false;
find('Delete all scrims for this team').handlers.click(); find('Confirm delete').handlers.click();
console.log(JSON.stringify({firstPreview,display,line:line && line.text,missing,duplicate,size,quota,unchanged,t1:f.scrimRead('T1'),c9:f.scrimRead('C9')}));
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertTrue(got["firstPreview"])
        self.assertTrue(got["display"])
        self.assertEqual(got["line"], "Scrims: won 2 of 3")
        self.assertEqual(got["missing"], [None, None])
        self.assertTrue(got["duplicate"])
        self.assertEqual((got["size"], got["unchanged"]), (3, 3))
        self.assertTrue(got["quota"])
        self.assertEqual(got["t1"], [])
        self.assertEqual(len(got["c9"]), 1)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_scrim_file_preview_and_stale_file_read(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const helpers = h.split('// scrim helpers')[1].split('// end scrim helpers')[0];
const ui = 'function scrimPickLine' + h.split('function scrimPickLine')[1].split('async function openTeam')[0];
const all = n => [n,...(n.children || []).flatMap(x => typeof x === 'object' && x ? all(x) : [])];
const el = (tag, attrs={}, ...children) => ({tag,...attrs,children:children.flat(Infinity).filter(x=>x!=null),handlers:attrs.on || {},
  addEventListener(name,fn){this.handlers[name]=fn;},querySelector(tag){return all(this).find(x=>x.tag===tag);},focus(){}});
const fill = (n,...children) => {n.children=children.flat(Infinity).filter(x=>x!=null);};
const localStorage = {getItem:()=>null,setItem(){}};
const section = new Function('localStorage','el','fill','t','ko','resolve','nG',helpers+ui+'return scrimSection("T1",["Faker"]);')
  (localStorage,el,fill,(k,e)=>e,x=>x,s=>s === 'Ahri' ? s : undefined,n=>n);
const find = text => all(section).find(x=>x.text===text), input = all(section).find(x=>x.id==='scrim-paste');
const file = all(section).find(x=>x.id==='scrim-file'), save = find('Save these rows');
const sheet = '2024-01-01,Faker,Ahri,W'; let finish;
input.value=sheet; find('Preview').handlers.click();
file.files=[{arrayBuffer:()=>new Promise(resolve=>finish=resolve)}]; const pending=file.handlers.change();
const cleared=input.value==='' && save.disabled;
input.value='new text'; input.handlers.input(); finish(new TextEncoder().encode(sheet).buffer);
(async()=>{ await pending; const stale=input.value==='new text' && save.disabled;
  file.files=[{arrayBuffer:async()=>new TextEncoder().encode(sheet).buffer}]; await file.handlers.change();
  const loaded=input.value===sheet && !save.disabled && file.value==='' && !!find('1 of 1 rows understood, 1 new.');
  file.files=[{arrayBuffer:async()=>{throw Error('read');}}]; await file.handlers.change();
  console.log(JSON.stringify([cleared,stale,loaded,save.disabled,!!find('Could not read the file. Choose a sheet saved as CSV.')]));
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [True] * 5)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_draft_request_does_not_send_local_scrims(self):
        check = r"""
const h = require('fs').readFileSync(process.argv[1], 'utf8');
const draft = h.match(/const draft = [^\n]+/)[0];
const api = 'async function api' + h.split('async function api')[1].split(/\r?\n}\r?\n/)[0] + '\n}';
const update = 'async function update' + h.split('async function update')[1].split(/\r?\n}\r?\n/)[0] + '\n}';
let sent; const fetch = async (path, opts) => { sent = {path,body:JSON.parse(opts.body)}; return {ok:false,json:async()=>({error:'stop'})}; };
const localStorage = {getItem:k => k === 'fdp-scrims:T1' ? JSON.stringify([{date:'2024-01-01',player:'PRIVATE_SCRIM_PLAYER',champion:'Ahri',result:'win',opponent:''}]) : null,setItem(){}};
const nodes = {}, $ = id => nodes[id] ||= {value:'3',setAttribute(){}};
const noop = () => {}, document = {querySelectorAll:()=>[]};
const run = new Function('fetch','localStorage','$','document','renderNextGame','renderLobby','chips','renderHistory','canUndoResult','fill','logo','el','sideKo','t','seriesBans','draftFailed',
  'const LANG="en", SAVE="save", META={matches:true}, series={wins:{},history:[]}; let pending=0, game=1;'+draft+'\n'+api+'\n'+update+'\ndraft.teams.blue="T1";return update();');
run(fetch,localStorage,$,document,noop,noop,noop,noop,()=>false,noop,noop,noop,x=>x,(k,e)=>e,()=>({blue:[],red:[]}),noop)
  .then(()=>console.log(JSON.stringify(sent))).catch(e=>{console.error(e);process.exitCode=1;});
"""
        r = subprocess.run(["node", "-e", check, str(PAGE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["path"], "/api/draft")
        self.assertEqual(got["body"]["teams"]["blue"], "T1")
        self.assertNotIn("PRIVATE_SCRIM_PLAYER", json.dumps(got["body"]))
        self.assertFalse(any("scrim" in key.lower() for key in got["body"]))

    def test_children_go_through_fill(self):
        # replaceChildren prints a null card as the text "null"; fill() drops it. Only fill itself may call it.
        self.assertEqual(PAGE.read_text(encoding="utf-8").count(".replaceChildren("), 1)


if __name__ == "__main__":
    unittest.main()
