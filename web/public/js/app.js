// The page: takes a mission, gets a run for it (preview, recorded or live) and plays it on the map and the flowchart.
import { loadWorld } from './world.js';
import { Timeline, clock } from './timeline.js';
import { preview } from './sim/simulate.js';
import { Floor, hasWebGL } from './scene/floor.js';
import { Flow } from './ui/flow.js';
import { Story } from './ui/story.js';
import { Transport } from './ui/transport.js';
import { Chat } from './ui/chat.js';
import { Sheet, rows } from './ui/sheet.js';
import { cartonArt, h, icon, setText } from './ui/dom.js';
import { Bays, Shot } from './film/scenes.js';
import { Cinema } from './ui/cinema.js';
import { Stage } from './film/film.js';
import { poster } from './ui/poster.js';
import { Live, connect, gazebo } from './live.js';
import { GazeboPanel } from './ui/gazebo.js';
import { EXAMPLES } from './examples.js';
import { due, rate } from './rate.js';

const $ = id => document.getElementById(id);
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const keep = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; } };
const state = { t: 0, playing: false, speed: 8, tl: null, live: null, view: 'flat', follow: 'husky1' };
const sheet = new Sheet();
let world, floor, flow, story, transport, portraits, cinema, stage, panel, news = () => {}, runs = [], backend = { on: false };

// ---- a run on the screen

function open(run, { play = !calm, at = 0 } = {}) {
  if (run.source !== 'live') { state.live?.stop(); state.live = null; }
  leaveHero();
  state.tl = new Timeline(run, world);
  state.t = at; state.playing = play && run.source !== 'live';
  floor?.open(state.tl); flow.open(state.tl); story.open(state.tl); transport.open(state.tl);
  floor?.look(state.view, { robot: state.follow });
  about();
  tick(performance.now(), true);
}

function about() {
  const { run, cards, boxes } = state.tl, source = { recorded: 'Recorded in Gazebo', preview: 'Preview', live: 'Live' }[run.source];
  const robots = new Set(cards.map(c => c.robot).filter(Boolean)).size, fact = (n, one, many) => h('div', {}, h('b', {}, String(n)), h('span', {}, n === 1 ? one : many));
  $('about').dataset.source = run.source;
  $('about').replaceChildren(
    h('p.source', {}, icon({ recorded: 'runs', preview: 'ideas', live: 'live' }[run.source], 17), source, run.date ? h('span.date', {}, new Date(run.date).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })) : null),
    h('div.paper', {},
      h('p.mission-text', { dir: 'auto' }, run.text), run.english && run.english !== run.text ? h('p.english', {}, run.english) : '',
      h('div.facts-row', {}, fact(boxes.filter(b => cards.some(c => c.box === b)).length, 'box', 'boxes'), fact(robots, 'robot', 'robots'), run.source === 'live' ? '' : h('div', {}, h('b', {}, clock(run.duration)), h('span', {}, run.source === 'preview' ? 'estimated' : 'min:sec')),
        run.source === 'live' && !state.live?.over ? h('button.outlined.small', { type: 'button', 'aria-label': 'Cancel this mission', onclick: cancelLive }, icon('stop', 14), 'Cancel') : '',
        h('strong.stamp', { id: 'stamp', hidden: true, role: 'status' }))),
  );
  state.told = told();
  stamp(true);
}
// what the ticket shows about a live run; when this changes the ticket is written again
const told = () => `${!!state.live?.over} ${state.tl.cards.map(c => `${c.box}${c.robot}`)}`;

const STAMPS = { COMPLETED: ['Done', 'good'], COMPLETED_PARTIAL: ['Part done', 'warn'], REJECTED: ['Refused', 'bad'], ESCALATED: ['Stopped', 'bad'], TIMED_OUT: ['Too late', 'bad'], CANCELED: ['Canceled', 'warn'], FAILED: ['Failed', 'bad'], CUT: ['Cut off', 'warn'] };
function stamp(now = false) {
  const e = $('stamp'), { tl } = state, mark = state.t >= tl.finish ? STAMPS[tl.run.status] : null;
  if (!e || e.hidden === !mark) return;
  e.hidden = !mark;
  if (mark) { e.textContent = mark[0]; e.dataset.tone = mark[1]; e.classList.toggle('still', now); }
}

function seek(t, { play = null } = {}) {
  state.t = Math.min(Math.max(0, t), state.tl.duration);
  if (play !== null) state.playing = play;
  if (state.live) state.live.follow = state.t >= state.tl.duration - 1;
  tick(performance.now(), true);
}

function toggle() {
  if (state.live) { state.live.follow = !state.live.follow; return; }
  if (!state.playing && state.t >= state.tl.duration) state.t = 0;
  state.playing = !state.playing;
}

let last = performance.now();
function tick(now, jump = false) {
  const dt = Math.min(0.1, Math.max(0, (now - last) / 1000)), { tl } = state;
  last = now;
  if (!tl) return;
  if (state.live?.follow) state.t = Math.min(tl.duration, Math.max(state.t + dt, tl.duration - 1.5));
  else if (state.playing) { state.t += dt * state.speed; if (state.t >= tl.duration) { state.t = tl.duration; state.playing = false; } }
  const playing = state.playing || !!state.live?.follow, view = { jump, playing };
  if (jump || playing || state.shown !== state.t) { flow.draw(state.t, view); story.draw(state.t); stamp(jump); }
  if (!stage) { flow.portray(now / 1000); cinema?.draw(tl, state.t, now / 1000); }
  transport.draw(state.t, { playing, speed: state.speed, live: !!state.live, behind: state.live && !state.live.follow });
  if (!stage && floor && floor.host.clientWidth) floor.draw(state.t, { now: now / 1000, playing: playing });
  state.shown = state.t;
}
const ready = due(), loop = now => { if (ready(now)) tick(now); requestAnimationFrame(loop); };

// ---- what the person asks for

function runPreview(text) {
  if (!text.trim()) { hint('Write a mission first.', true); field().focus(); return; }
  hint('');
  let run;
  try { run = preview(text, world); } catch (e) { console.error(e); hint('The preview could not work this one out. Try it in other words.', true); return; }
  location.hash = '';
  open(run);
}

async function openRecorded(id, play) {
  try {
    const r = await fetch(`data/runs/${id}.json`);
    if (!r.ok) throw new Error(String(r.status));
    const run = await r.json();
    sheet.close();
    $('text').value = run.text;
    open(run, { play: play ?? !calm });
    history.replaceState(null, '', `#run=${id}`);
  } catch (e) { console.error(e); toast('That run could not be loaded.'); }
}

async function send(text) {
  if (!text.trim()) { hint('Write a mission first.', true); field().focus(); return; }
  if (!backend.on) return wake(text);
  hint('Sending');
  try {
    const live = await Live.send(text, world, { onrun: liveRun, onquestion: question });
    state.live?.stop();
    state.live = live;
    hint('');
  } catch (e) { hint(e.message, true); }
}

// Gazebo is closed: open it, and send the mission when the robots are ready
let waiting = null, failed = null;
async function wake(text) {
  waiting = text;
  hint('');
  try { await gazebo('open'); } catch (e) { waiting = null; hint(e.message, true); }
  news();
}

function heard(info) {
  const was = backend;
  backend = info;
  rate.gazebo(info.on || ['starting', 'ready', 'stopping'].includes(info.gazebo?.state));
  if (info.gazebo && info.gazebo.state !== was.gazebo?.state && ['failed', 'stopping', 'off'].includes(info.gazebo.state)) { failed = waiting; waiting = null; }
  panel.tell(info.gazebo, waiting);
  if (was.on !== info.on || can(was) !== can(info)) buttons();
  if (was.on && !info.on) { state.live?.lost?.(); toast(info.gazebo ? 'Gazebo is closed' : 'The robots’ system stopped answering'); }
  if (!was.on && info.on) {
    if (waiting) { const text = waiting; waiting = null; send(text); } else toast(info.gazebo ? 'Gazebo is open. Send a mission' : 'Connected to the robots’ system');
  }
}
const can = b => b.on || !!b.gazebo?.can;

function liveRun(run, first) {
  if (first) { location.hash = ''; open(run); return; }
  const tl = state.tl = new Timeline(run, world);
  floor?.refresh(tl); flow.update(tl); story.open(tl, true); transport.open(tl);
  if (state.told !== told()) about();
  talked(run);
}

async function cancelLive() {
  try { toast(await state.live.cancel()); } catch (e) { toast(e.message); }
}

// a mission that is not clear: Claude talks with the person until it is (ui/chat.js)
let chat = null;
function question(q, stopped) {
  if (stopped) { chat?.close(); return; }
  if (q) chat ??= new Chat($('pane-map'));
  chat?.ask(q, (id, text) => state.live.answer(id, text));
}
function talked(run) {
  const a = run.attempts[0];
  if (!chat || run.source !== 'live' || a.end === Infinity) return;
  chat.end(a.ok ? `Got it, the robots are on it. ${a.summary}` : run.status === 'CANCELED' ? 'The mission is cancelled. No box was moved.' : a.refused);
}

// ---- panels

function showRuns() {
  sheet.show('Recorded in Gazebo', h('ul.gallery', {}, runs.map(r => h('li', {}, h('button', { type: 'button', onclick: () => openRecorded(r.id) }, poster(r, world),
    h('span.name', {}, r.title), h('span.shows', {}, r.shows),
    h('span.facts', { data: { status: r.status } }, icon({ COMPLETED: 'check', REJECTED: 'close' }[r.status] ?? 'alert', 16), { COMPLETED: 'Complete', REJECTED: 'Refused', ESCALATED: 'Failed' }[r.status] ?? r.status, h('span', {}, clock(r.duration)), h('span', {}, `${r.boxes} ${r.boxes === 1 ? 'box' : 'boxes'}`)))))), { wide: true });
}

function showExamples() {
  sheet.show('Examples', h('ul.gallery.plainlist', {}, EXAMPLES.map(e => h('li', {}, h('button', { type: 'button', onclick: () => { $('text').value = e.text; sheet.close(); runPreview(e.text); } }, h('span.name', { dir: 'auto' }, e.text), h('span.shows', {}, e.shows))))));
}

function showCard(c) {
  const now = state.tl.cardAt(c, state.t), { run } = state.tl, label = c.box ? world.label(c.box) : '', box = c.box && world.boxes[c.box];
  const name = { PICK: `Pick ${label}`, PLACE: `Put ${label} down`, INSPECT: 'Check a place', REPORT: 'Report', GO: 'Drive' }[c.kind];
  const known = { next: 'Next in the queue', wait: 'Waits for other tasks', go: 'The robot is on its way', work: 'The robot is working', done: 'Done', failed: 'Failed', dropped: 'Dropped' }[now.state];
  sheet.show(name, [
    rows([['State', known], ['Robot', now.state === 'wait' || now.state === 'next' ? 'Not handed out yet' : c.robot], ['Place', world.placeName(c.node)],
      ['Waits for', c.deps.map(id => state.tl.cardOf[id]).map(d => `${{ PICK: 'Pick', PLACE: 'Put' }[d.kind] ?? 'Check'} ${d.box ? world.label(d.box) : ''}`).join(', ')],
      ['Box', box ? `${box.kg} kg, shelf level ${box.level}` : null], ['Can carry it', box ? world.carriers(c.box).join(', ') : null],
      ['Set off', c.begun != null && state.t >= c.begun ? clock(c.begun) : null], ['Arrived', c.work != null && state.t >= c.work ? clock(c.work) : null], ['Done', c.end != null && state.t >= c.end ? clock(c.end) : null]]),
    h('h3', {}, 'In the system'), rows([['Step', h('code', {}, c.id)], ['Node', h('code', {}, c.node ?? '')], ['Tasks', h('code', {}, [c.go?.type, c.act?.type].filter(Boolean).join(' + '))]]),
    run.source === 'preview' ? h('p.quiet', {}, 'Preview: how long a pick or put-down takes is the usual time from recorded runs.') : null,
  ]);
}

function showEvent(e) {
  sheet.show(e.text.charAt(0).toUpperCase() + e.text.slice(1), [
    e.picture ? h('img.shot', { src: `data/${e.picture}`, alt: 'What the robot’s camera saw when it asked for help' }) : null,
    e.detail ? h('p.lead', { dir: 'auto' }, e.detail) : null,
    e.reason ? [h('h3', {}, 'The model’s own words'), h('p.words', { dir: 'auto' }, e.reason)] : null,
    e.raw ? [h('h3', {}, 'The full answer'), h('pre', { tabindex: '0' }, e.raw)] : null,
  ].flat());
}

function showHelp() {
  const li = (ic, name, text) => h('li', {}, h('span.disc', {}, icon(ic)), h('div', {}, h('b', {}, name), h('p', {}, text)));
  sheet.show('How this works', [h('ul.how', {},
    li('ideas', 'Preview', 'Your mission is planned by rules built into this page and driven on the real warehouse map. It is an estimate, not Gazebo.'),
    li('runs', 'Recorded runs', 'Real Gazebo runs from the project’s logs: the model’s plans, the robots’ positions and every decision.'),
    li('live', 'Live', can(backend) ? 'Your mission really runs: Gazebo opens on this computer, the project’s planner writes the plan and the robots do it. The page shows what they report.' : backend.gazebo?.why ?? 'Not connected. Start the page with server.py on the computer that has Gazebo.')),
  h('h3', {}, 'In the flowchart'), h('ul.how', {},
    li('hand', 'Queue', 'Tasks wait here until a free robot that can do them takes one.'),
    li('go', 'Two bars on a card', 'The first fills while the robot drives, the second while it works.'),
    li('help', 'Supervisor', 'Steps in when a robot is stuck: try again, change the plan, or call a person.'))]);
}

// ---- the opening screen

const field = () => (stage ? $('hero-text') : $('text'));
const STARTERS = [
  { text: 'Swap A-032 with A-043, and at the same time take D-006 to the dock', name: 'Trade two boxes', art: 'swap' },
  { text: 'Take A-037 and D-006 to the dock, but D-006 has to arrive first', name: 'Deliver in order', art: 'order' },
  { text: 'Take A-037 to the dock, then inspect zone B', name: 'Deliver, then inspect', art: 'look' },
];

function showHero() {
  if (stage) return;
  state.playing = false;
  $('hero').hidden = false; $('main').inert = true;
  document.body.classList.add('at-start');
  stage = hasWebGL() ? new Stage($('stage'), { calm }) : { close() {}, theme() {} };
  stage.theme(document.documentElement.dataset.theme === 'dark');
  $('hero-text').value = $('text').value && state.tl?.run.source !== 'recorded' ? $('text').value : '';
  hint('');
  history.replaceState(null, '', location.pathname);
}

function leaveHero() {
  if (!stage) return;
  const old = stage, hero = $('hero');
  stage = null;
  $('main').inert = false;
  document.body.classList.remove('at-start');
  const gone = () => { hero.hidden = true; old.close(); };
  if (calm) gone();
  else hero.animate([{ transform: 'none' }, { transform: 'translateY(-101%)' }], { duration: 620, easing: 'cubic-bezier(.6,0,.2,1)' }).finished.then(gone, gone);
}

function starterArt(kind) {
  const arrow = icon({ swap: 'swap', order: 'go', look: 'look' }[kind], 20);
  return h('span.mini', {}, cartonArt(34), arrow, kind === 'look' ? null : cartonArt(34));
}

// ---- small things

let toastTimer;
function toast(text) { const t = $('toast'); t.textContent = text; t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4500); }
function hint(text, bad = false) { for (const id of ['hint', 'hero-hint']) { setText($(id), text); $(id).classList.toggle('bad', bad); } }

function buttons() {
  const make = (id, more) => {
    const from = $(id);
    const go = can(backend)
      ? [h('button.filled', { type: 'submit' }, icon('live', 20), backend.gazebo ? 'Run in Gazebo' : 'Send to the robots'), h('button.outlined', { type: 'button', onclick: () => ask(from, runPreview) }, 'Preview')]
      : [h('button.filled', { type: 'submit' }, icon('play', 20), 'Preview')];
    return [...go, more];
  };
  for (const id of ['actions', 'hero-actions']) $(id).classList.toggle('three', can(backend));
  $('actions').replaceChildren(...make('text', h('button.outlined', { type: 'button', onclick: showExamples }, 'Examples')));
  $('hero-actions').replaceChildren(...make('hero-text', h('button.outlined', { type: 'button', onclick: showRuns }, 'Watch a real run')));
}

function ask(from, how = can(backend) ? send : runPreview) { $('text').value = from.value; how(from.value); }

function theme(name) {
  document.documentElement.dataset.theme = name;
  keep('theme', name);
  const dark = name === 'dark', b = $('theme');
  b.replaceChildren(icon(dark ? 'sun' : 'moon'));
  b.setAttribute('aria-label', dark ? 'Switch to light' : 'Switch to dark');
  floor?.theme(dark); portraits?.theme(dark); cinema?.shot.theme(dark); stage?.theme(dark);
}

function setView(view, robot) {
  state.view = view;
  if (robot) state.follow = robot;
  for (const b of $('views').querySelectorAll('button[data-view]')) b.setAttribute('aria-pressed', String(b.dataset.view === view && (view !== 'follow' || b.dataset.robot === state.follow)));
  floor?.look(view, { robot: state.follow });
  $('pane-map').dataset.view = view;
}

function setTab(tab) {
  $('main').dataset.tab = tab;
  for (const b of $('tabs').children) b.setAttribute('aria-selected', String(b.dataset.tab === tab));
  if (state.tl) tick(performance.now(), true);
}

async function start() {
  $('logo').replaceChildren(h('img', { src: 'icon.svg', alt: '', width: '26', height: '26' }));
  $('open-runs').append(icon('runs'), h('span', {}, 'Recorded runs'));
  $('open-help').append(icon('help'));
  theme(document.documentElement.dataset.theme);
  $('open-runs').onclick = showRuns; $('open-help').onclick = showHelp;
  $('theme').onclick = () => theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  for (const [form, box] of [['composer', 'text'], ['hero-form', 'hero-text']]) {
    $(form).onsubmit = e => { e.preventDefault(); ask($(box)); };
    $(box).onkeydown = e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) $(form).requestSubmit(); };
  }
  $('home').onclick = showHero;
  $('starters').append(...STARTERS.map(x => h('li', {}, h('button', { type: 'button', title: x.text, onclick: () => { $('text').value = x.text; runPreview(x.text); } }, starterArt(x.art), h('span.name', {}, x.name)))));
  buttons();
  panel = new GazeboPanel({ button: $('gazebo'), card: $('boot'), sheet, say: toast, again: what => { if (!what && failed) wake(failed); else if (!what) panel.turn('open'); else news(); } });

  try {
    [world, runs] = await Promise.all([loadWorld(), fetch('data/runs.json').then(r => { if (!r.ok) throw new Error('The list of runs did not load.'); return r.json(); })]);
  } catch (e) {
    console.error(e);
    $('main').replaceChildren(h('div.panel.broken', {}, icon('alert', 28), h('p', {}, 'The warehouse map did not load. Start the page with server.py and reload.')));
    return;
  }

  if (hasWebGL()) {
    floor = new Floor($('pane-map'), world, { calm });
    floor.theme(document.documentElement.dataset.theme === 'dark');
    Promise.all(['700 60px "Barlow Condensed"', '600 12px Barlow'].map(f => document.fonts.load(f))).catch(() => {}).then(() => { floor.building.signs(); floor.measureTags(); });
  } else $('pane-map').append(h('div.broken', {}, icon('alert', 28), h('p', {}, 'This browser cannot draw the map (WebGL is off). The flowchart still works.')));
  if (floor) {
    const dark = document.documentElement.dataset.theme === 'dark', shot = new Shot({ calm });
    portraits = new Bays({ calm }); portraits.theme(dark); shot.theme(dark); cinema = new Cinema($('cinema'), shot, { calm });
  } else $('cinema').hidden = true;
  flow = new Flow($('pane-flow'), world, { calm, onpick: showCard, portraits });
  story = new Story($('pane-story'), { onseek: t => seek(t), onmore: showEvent });
  transport = new Transport($('transport'), world, { onseek: t => seek(t), ontoggle: toggle, onspeed: v => { state.speed = v; }, onlive: () => { state.live.follow = true; } });

  const view = (name, ic, text, robot) => h('button', { type: 'button', 'aria-pressed': 'false', data: { view: name, ...(robot ? { robot } : {}) }, title: robot ? `Follow ${robot}` : null, onclick: () => setView(name, robot) }, ic ? icon(ic, 18) : h('i.dot', { data: { robot } }), text);
  $('views').append(h('div.group', { role: 'group', 'aria-label': 'View' }, view('flat', 'map', 'Map'), view('solid', 'cube', '3D')), h('div.group', { role: 'group', 'aria-label': 'Follow a robot' }, world.robotIds.map(id => view('follow', null, id, id))));
  $('zoom').append(...[['plus', 'Zoom in', () => floor?.zoom(0.75)], ['minus', 'Zoom out', () => floor?.zoom(1.33)], ['fit', 'Show the whole run', () => setView(state.view)]].map(([ic, name, f]) => h('button', { type: 'button', 'aria-label': name, title: name, onclick: f }, icon(ic, 18))));
  $('tabs').append(...[['map', 'Map'], ['flow', 'Tasks'], ['story', 'Story']].map(([id, name]) => h('button', { type: 'button', role: 'tab', 'aria-controls': `pane-${id}`, data: { tab: id }, onclick: () => setTab(id) }, name)));
  $('tabs').onkeydown = e => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!d) return; const all = [...$('tabs').children], n = all[(all.indexOf(document.activeElement) + d + all.length) % all.length]; n.focus(); setTab(n.dataset.tab); };
  setTab('map'); setView('flat');
  addEventListener('keydown', e => {
    if (e.target.closest('input, textarea, button, dialog, [role=region]') && e.key === ' ') return;
    if (e.target.closest('input[type=text], textarea, dialog')) return;
    if (stage) return;
    if (e.key === ' ') { e.preventDefault(); toggle(); }
    if (e.key === 'ArrowRight' && e.target === document.body) seek(state.t + 10);
    if (e.key === 'ArrowLeft' && e.target === document.body) seek(state.t - 10);
  });

  const wanted = new URLSearchParams(location.hash.slice(1));
  if (wanted.get('mission')) { $('text').value = wanted.get('mission'); runPreview(wanted.get('mission')); }
  else if (runs.some(r => r.id === wanted.get('run'))) await openRecorded(wanted.get('run'));
  else { await openRecorded('swap-and-deliver', false); $('text').value = ''; showHero(); }
  requestAnimationFrame(loop);
  news = connect(heard);
}

window.app = { state, seek, setView, get floor() { return floor; }, get flow() { return flow; } };
start();
