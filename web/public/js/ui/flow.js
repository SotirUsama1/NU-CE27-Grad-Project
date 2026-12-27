// The flowchart: how a mission becomes work, and which robot takes which piece.
// Top: mission -> planner -> rule check -> dispatcher, with the supervisor beside them.
// Below: a queue, and one lane per robot. A card leaves the queue the moment a robot claims it.
import { character } from './characters.js';
import { cartonArt, h, icon, s, setData, setText } from './dom.js';
import { clamp } from '../world.js';
import { clock } from '../timeline.js';

const ROW = 116, CARD = 84, QUEUE = 48, STAGES = [['mission', 'note', 'Mission'], ['planner', 'plan', 'Planner'], ['rules', 'rules', 'Rule check'], ['dispatch', 'hand', 'Dispatcher'], ['supervisor', 'help', 'Supervisor']];
const ICONS = { PICK: 'pick', PLACE: 'place', INSPECT: 'look', REPORT: 'note', GO: 'go' };

export class Flow {
  constructor(host, world, { calm, onpick, portraits = null }) {
    Object.assign(this, { host, world, calm, onpick, portraits });
    this.stages = {};
    const line = h('ol.stages', { 'aria-label': 'From mission to work' });
    for (const [id, ic, name] of STAGES) {
      const e = this.stages[id] = h('li.stage', { data: { stage: id, state: 'off' } }, h('span.disc', {}, icon(ic)), h('span.name', {}, name));
      line.append(e);
    }
    this.parcel = h('span.parcel', { 'aria-hidden': 'true' }, cartonArt(38));
    this.belt = h('div.beltline', { 'aria-hidden': 'true' }, h('i.ribs'), this.parcel);
    this.say = h('p.said', { role: 'status' });
    this.heads = h('div.heads');
    this.edges = s('svg', { class: 'edges', 'aria-hidden': 'true' });
    this.board = h('div.board', {}, this.edges);
    this.scroller = h('div.lanes', { tabindex: '0', role: 'region', 'aria-label': 'Tasks by robot' }, this.heads, this.board);
    this.empty = h('p.none');
    host.append(h('div.line', {}, line, this.belt), this.say, this.scroller, this.empty);
    this.scroller.addEventListener('wheel', () => { this.byHand = performance.now(); }, { passive: true });
    this.scroller.addEventListener('pointerdown', () => { this.byHand = performance.now(); });
    new ResizeObserver(() => { this.width = 0; this.plates = null; if (this.timeline) this.draw(this.t, { jump: true }); }).observe(this.scroller);
  }

  open(timeline) {
    this.timeline = timeline;
    this.key = null; this.t = 0; this.width = 0; this.byHand = 0; this.plates = null;
    this.cards = {};
    this.board.replaceChildren(this.edges);
    this.used = this.needed(timeline);
    this.columns = {};
    this.heads.replaceChildren(this.count = h('div.head.queue', {}, h('span.what', {}, 'Queue'), h('span.number', {}, '0')));
    for (const id of this.world.robotIds) {
      const rests = !this.used.includes(id), bot = this.figure(id, rests);
      const doing = h('span.doing');
      const head = h('div.head', { data: { robot: id, rests }, title: rests ? `${id} is not needed for this mission` : null }, h('span.plate', {}, bot), h('span.what', {}, id), doing);
      this.columns[id] = { bot, doing, head, rests };
      this.heads.append(head);
      this.board.append(h('div.lane', { data: { robot: id, rests } }));
    }
    for (const c of timeline.cards) this.make(c);
    this.scroller.scrollTop = 0;
  }

  // the robot itself, drawn live over its plate; a flat figure where the browser has no WebGL
  figure(id, rests) { return this.portraits ? Object.assign(h('span'), { mood() {} }) : character(id, rests ? 34 : 60); }

  // called on every frame: faces blink and arms move also while the run stands still
  portray(now) {
    if (!this.portraits || !this.robots || !this.host.clientWidth || this.scroller.hidden) return;
    const still = this.calm && !this.portraits.fresh, key = this.robots.map(r => `${r.mood}${r.holding}`).join() + this.width + this.station + STAGES.map(([id]) => this.stages[id].dataset.state);
    if (still && key === this.seen || !still && now - (this.drew ?? 0) < 0.015) return;
    this.seen = key; this.drew = now;
    if (!this.plates) {
      const canvas = this.portraits.renderer.domElement, box = this.host.getBoundingClientRect(), rect = (e, round) => { const p = e.getBoundingClientRect(); return { x: Math.round(p.left - box.left), y: Math.round(p.top - box.top), w: Math.round(p.width), h: Math.round(p.height), round }; };
      if (canvas.parentNode !== this.host) { this.host.append(canvas); this.host.classList.add('film'); }
      const line = rect(this.belt, 0), at = {};
      for (const id of this.world.robotIds) { const { head } = this.columns[id]; if (head.style.visibility !== 'hidden' && head.firstChild.clientWidth > 8) at[id] = rect(head.firstChild, 14); }
      const all = [line, ...Object.values(at)];
      this.plates = { line, at }; this.portraits.fit(Math.round(box.width), Math.max(...all.map(r => r.y + r.h)), all);
    }
    const { line, at } = this.plates;
    this.portraits.draw({ ...line, at: this.station ?? 0, bad: this.belt.dataset.state === 'bad', states: Object.fromEntries(STAGES.map(([id]) => [id, this.stages[id].dataset.state])) },
      this.robots.filter(r => at[r.id]).map(r => ({ state: r, rests: this.columns[r.id].rests, rolled: this.timeline.metres(r.id, this.t), ...at[r.id] })), now);
  }

  make(c) {
    const { world } = this, label = c.box ? world.label(c.box) : '', place = world.placeName(c.node);
    const name = { PICK: `Pick ${label}`, PLACE: `Put ${label}`, INSPECT: 'Check', REPORT: 'Report', GO: 'Drive' }[c.kind];
    const where = c.kind === 'PLACE' ? (c.node === 'dock' ? 'on the dock' : `${world.isBox(c.node.replace(/^slot:/, '')) ? 'on' : 'at'} ${place}`) : c.kind === 'PICK' ? 'from its shelf' : place;
    const e = h('button.card', { type: 'button', onclick: () => this.onpick(c), data: { kind: c.kind } },
      h('span.ic', {}, c.box ? cartonArt(38, c.kind === 'PICK' ? 'out' : 'in') : icon(ICONS[c.kind], 22)), h('span.title', {}, name), h('span.where', {}, where),
      h('span.bars', {}, h('i.drive', {}, h('b')), h('i.work', {}, h('b'))), h('span.state'), h('span.mark'));
    this.cards[c.id] = { e, c, state: e.querySelector('.state'), mark: e.querySelector('.mark'), drive: e.querySelector('.drive b'), work: e.querySelector('.work b') };
    this.board.append(e);
  }

  needed(timeline) {
    const used = this.world.robotIds.filter(id => timeline.cards.some(c => c.robot === id));
    return used.length ? used : this.world.robotIds;
  }

  // live runs grow while they are watched
  update(timeline) {
    if (!this.timeline || timeline.run.id !== this.timeline.run.id || String(this.needed(timeline)) !== String(this.used)) { const at = this.scroller.scrollTop; this.open(timeline); this.scroller.scrollTop = at; return; }
    this.timeline = timeline;
    const ids = new Set(timeline.cards.map(c => c.id));
    for (const id in this.cards) if (!ids.has(id)) { this.cards[id].e.remove(); delete this.cards[id]; }
    for (const c of timeline.cards) if (this.cards[c.id]) this.cards[c.id].c = c; else this.make(c);
    this.key = null;
  }

  measure() {
    const w = this.scroller.clientWidth;
    if (w === this.width || !w) return;
    this.width = w; this.plates = null;
    const rests = this.world.robotIds.length - this.used.length, narrow = w < 430;
    const q = narrow ? 96 : 132, rest = narrow ? 0 : 74, each = (w - q - rests * rest) / this.used.length;
    this.board.classList.toggle('tight', each < 164);
    this.at = { queue: { x: 0, w: q } };
    let x = q;
    for (const id of this.world.robotIds) { const width = this.columns[id].rests ? rest : each; this.at[id] = { x, w: width }; x += width; }
    this.heads.style.gridTemplateColumns = [q, ...this.world.robotIds.map(id => this.at[id].w)].map(v => `${v}px`).join(' ');
    for (const id in this.columns) this.columns[id].head.style.visibility = this.at[id].w ? '' : 'hidden';
    [...this.board.querySelectorAll('.lane')].forEach(l => { const a = this.at[l.dataset.robot]; l.style.left = `${a.x}px`; l.style.width = `${a.w}px`; });
    this.key = null;
  }

  draw(t, { jump = false, playing = false } = {}) {
    const tl = this.timeline, last = this.t;
    if (!tl) return;
    this.t = t;
    this.measure();
    if (!this.at) return;
    const frame = tl.at(t);
    this.pipeline(t, frame);

    this.robots = frame.robots;
    for (const r of frame.robots) {
      const col = this.columns[r.id];
      col.bot.mood(r.mood);
      setData(col.head, 'mood', r.mood);
      setText(col.doing, col.rests ? '' : r.text);
    }

    // where each card belongs now
    const spots = {}, queue = tl.cards.filter(c => ['wait', 'next'].includes(frame.cards[c.id].state) || (['dropped', 'failed'].includes(frame.cards[c.id].state) && !c.robot));
    queue.sort((a, b) => a.row - b.row || a.ready - b.ready);
    queue.forEach((c, i) => { spots[c.id] = { x: 6, y: 8 + i * (QUEUE + 6), w: this.at.queue.w - 12, h: QUEUE, col: 'queue' }; });
    let used = {};
    const shown = tl.cards.filter(c => !spots[c.id] && frame.cards[c.id].state !== 'hidden' && c.robot).sort((a, b) => a.row - b.row);
    // rows close up when nothing is in them yet
    const rows = [...new Set(shown.map(c => c.row))].sort((a, b) => a - b);
    for (const c of shown) { const a = this.at[c.robot]; spots[c.id] = { x: a.x + 7, y: 10 + rows.indexOf(c.row) * ROW, w: a.w - 14, h: CARD, col: c.robot }; used[c.robot] = true; }
    setText(this.count.lastChild, String(queue.filter(c => !['dropped', 'failed'].includes(frame.cards[c.id].state)).length));

    this.board.classList.toggle('jump', jump || this.calm);
    const key = tl.cards.map(c => { const p = spots[c.id]; return p ? `${c.id}:${p.x | 0},${p.y},${p.w | 0}` : ''; }).join('|');
    if (key !== this.key) {
      this.key = key;
      for (const c of tl.cards) {
        const { e } = this.cards[c.id], p = spots[c.id];
        const fresh = e.hidden;
        e.hidden = !p;
        if (!p) continue;
        if (fresh) e.classList.add('jump');
        Object.assign(e.style, { transform: `translate(${p.x}px, ${p.y}px)`, width: `${p.w}px`, height: `${p.h}px` });
        setData(e, 'col', p.col === 'queue' ? 'queue' : 'lane');
        if (p.col !== 'queue') setData(e, 'robot', p.col); else delete e.dataset.robot;
        if (fresh) { e.offsetWidth; e.classList.remove('jump'); }
      }
      this.tall = Math.max(120, ...Object.values(spots).map(p => p.y + p.h + 14));
      this.board.style.minHeight = `${this.tall}px`;
      this.wire(spots, frame);
    }
    for (const c of tl.cards) this.fill(c, frame.cards[c.id], t);
    for (const w of this.wires ?? []) { const on = frame.cards[w.from].state === 'done'; if (w.on !== on) { w.on = on; w.path.classList.toggle('on', on); } }

    if (playing && !jump && !this.calm) for (const w of this.wires) { const end = tl.cardOf[w.from].end; if (end > last && end <= t) this.pulse(w.path); }
    const nothing = !tl.cards.length;
    this.empty.hidden = !nothing; this.scroller.hidden = nothing;
    if (nothing) setText(this.empty, tl.run.refusal && t >= tl.finish ? 'Refused, so there is nothing to hand out.' : 'No tasks yet.');
    this.scroll(spots, frame, playing);
  }

  fill(c, now, t) {
    const card = this.cards[c.id], { e, state, mark, drive, work } = card;
    if (e.hidden) return;
    setData(e, 'state', now.state);
    const waits = c.deps.filter(id => this.timeline.cardAt(this.timeline.cardOf[id], t).state !== 'done').map(id => this.timeline.cardOf[id]);
    const text = {
      next: 'Next', wait: waits.length ? `After ${waits[0].box ? this.world.label(waits[0].box) : this.world.placeName(waits[0].node)}` : 'Waits', go: 'On the way', failed: 'Failed', dropped: 'Dropped',
      work: { PICK: 'Picking up', PLACE: 'Putting down', INSPECT: 'Looking' }[c.kind] ?? 'Working', done: `Done ${clock(c.end)}`,
    }[now.state] ?? '';
    setText(state, text);
    const past = ['work', 'done'].includes(now.state), part = now.part;
    drive.style.transform = `scaleX(${past ? 1 : now.state === 'go' || now.state === 'failed' ? part ?? 0.5 : 0})`;
    work.style.transform = `scaleX(${now.state === 'done' ? 1 : now.state === 'work' ? part ?? 0.5 : 0})`;
    const tries = c.tries.filter(x => x <= t).length;
    setText(mark, tries ? `try ${tries + 1}` : c.added ? 'new' : '');
  }

  // lines from a card to the cards that wait for it
  wire(spots) {
    this.edges.setAttribute('width', this.width); this.edges.setAttribute('height', this.tall);
    this.edges.replaceChildren();
    this.wires = [];
    for (const c of this.timeline.cards) for (const from of c.deps) {
      const a = spots[from], b = spots[c.id];
      if (!a || !b || a.col === 'queue' && b.col !== 'queue') continue;
      let d;
      if (b.col === 'queue') {
        if (a.col !== 'queue') continue; // its card says what it waits for
        const x = a.x + 1, y0 = a.y + a.h / 2, y1 = b.y + b.h / 2, out = 5;
        d = `M${x} ${y0}C${x - out} ${y0} ${x - out} ${y1} ${x} ${y1}`;
      } else {
        const x0 = a.x + a.w / 2, y0 = a.y + a.h, x1 = b.x + b.w / 2 + (a.col === b.col ? 0 : Math.sign(a.x - b.x) * Math.min(26, b.w / 4)), y1 = b.y, drop = Math.max(14, (y1 - y0) * 0.6);
        if (y1 < y0) continue;
        // a line in its own lane goes straight down unless another card is in between
        const between = Object.values(spots).some(p => p !== a && p !== b && p.col === a.col && p.y > a.y && p.y < b.y);
        d = a.col === b.col && between ? `M${a.x + 3} ${y0 - 8}C${a.x - 7} ${y0 + 10} ${a.x - 7} ${y1 - 10} ${b.x + 3} ${y1 + 8}` : `M${x0} ${y0}C${x0} ${y0 + drop} ${x1} ${y1 - drop} ${x1} ${y1}`;
      }
      const path = s('path', { d, class: 'wire' });
      this.edges.append(path);
      this.wires.push({ from, to: c.id, path, on: false });
    }
  }

  pulse(path) {
    const dot = s('circle', { r: 4.5, class: 'pulse' });
    this.edges.append(dot);
    dot.style.offsetPath = `path("${path.getAttribute('d')}")`;
    dot.animate([{ offsetDistance: '0%', opacity: 1 }, { offsetDistance: '100%', opacity: 1, offset: 0.9 }, { offsetDistance: '100%', opacity: 0 }], { duration: 750, easing: 'cubic-bezier(.4,0,.2,1)' }).finished.then(() => dot.remove(), () => dot.remove());
  }

  scroll(spots, frame, playing) {
    if (!playing || performance.now() - this.byHand < 6000) return;
    const busy = this.timeline.cards.filter(c => ['go', 'work'].includes(frame.cards[c.id].state)).map(c => spots[c.id]).filter(Boolean);
    if (!busy.length) return;
    const top = Math.min(...busy.map(p => p.y)), foot = Math.max(...busy.map(p => p.y + p.h)), view = this.scroller.clientHeight - this.heads.offsetHeight;
    const now = this.scroller.scrollTop, want = clamp(foot + 24 - view, 0, Math.max(0, top - 8));
    if (top - 8 < now || foot + 8 > now + view) this.scroller.scrollTop = this.calm ? want : now + (want - now) * 0.15;
  }

  pipeline(t, frame) {
    const { run } = this.timeline, set = (id, state) => setData(this.stages[id], 'state', state);
    const n = run.attempts.findIndex(a => t < a.end), now = n < 0 ? run.attempts.length - 1 : n, a = run.attempts[now];
    const thinking = a && n >= 0 && t >= a.start, sent = n > 0 && t < a.start || n > 0 && t - run.attempts[n - 1].end < 2.5;
    const done = n < 0 && run.attempts.length > 0;
    set('mission', t > 0 || run.attempts.length ? 'done' : 'on');
    set('planner', thinking ? 'on' : sent ? 'on' : done || n > 0 ? 'done' : 'off');
    set('rules', sent || done && !a.ok ? 'bad' : done ? 'done' : 'off');
    const left = Object.values(frame.cards).some(c => ['wait', 'next'].includes(c.state));
    set('dispatch', done && a.ok ? (left && !frame.over ? 'on' : 'done') : 'off');
    const d = run.decisions.find(x => t >= (x.seenAt ?? x.t - 4) && t < x.t + 12);
    const ask = this.timeline.openQuestion(t);
    set('supervisor', ask?.robot || d ? (d && t >= d.t && d.kind === 'ESCALATE' ? 'bad' : 'on') : run.decisions.some(x => x.t <= t) ? 'done' : 'off');
    this.stages.planner.classList.toggle('back', !!sent);
    // the parcel on the belt is the mission: it rides to the station that has it now, and back when a plan is refused
    const at = !t && !run.attempts.length ? 0 : thinking || sent ? 1 : done && !a.ok ? 2 : done ? (ask || d ? 4 : 3) : 0;
    if (at !== this.station) { // the belt runs only while the box rides
      this.station = at; this.belt.style.setProperty('--at', at);
      this.belt.dataset.rides = ''; clearTimeout(this.riding); this.riding = setTimeout(() => delete this.belt.dataset.rides, 760);
    }
    setData(this.belt, 'state', done && !a.ok ? 'bad' : frame.over ? 'done' : 'on');

    const says = ask && !ask.robot ? 'The mission is not clear yet. Claude talks with you about it.' : ask ? `Supervisor asks: ${run.decisions.find(x => x.kind === 'ASK_PERSON' && Math.abs(x.t - ask.t) < 6)?.plain ?? ask.text}`
      : d ? (t < d.t ? `${d.robot ?? 'A robot'} is stuck. The supervisor looks at it.` : `Supervisor: ${d.plain ?? d.reason}`)
        : sent ? `Plan ${n} sent back: ${run.attempts[n - 1].errors[0] ?? ''}`
          : thinking ? `The planner writes ${run.attempts.length > 1 ? `plan ${now + 1}` : 'the plan'}`
            : done && a.refused ? `Refused: ${a.refused}`
              : done && a.ok ? (left && !frame.over ? 'The dispatcher gives each task to a free robot that can do it' : frame.over ? (run.status === 'COMPLETED' ? 'All done' : '') : 'Every task has a robot') : '';
    setText(this.say, says);
    this.say.classList.toggle('bad', !!sent || !!(done && a.refused));
  }
}
