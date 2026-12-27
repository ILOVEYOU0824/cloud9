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
