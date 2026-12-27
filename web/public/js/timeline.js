// A run (recorded, previewed or live) as something you can ask "what was happening at second t?".
// Everything on screen - map, flowchart, story, scrubber - is drawn from Timeline.at(t).

import { BELT, clamp, dropSpot, truckSlot, wrap } from './world.js';

const KIND = { WAIT_FOR_LOAD: 'PICK', WAIT_FOR_UNLOAD: 'PLACE', INSPECT_ZONE: 'INSPECT', REPORT_STATUS: 'REPORT' };
const GOING = ['SUBMITTED', 'PARSED', 'PLANNED', 'RUNNING', 'CANCELING', 'WAITING_FOR_ANSWER'];
const GRIP = 0.55, LET_GO = 0.6; // when in a pick / put-down the box changes hands, as a share of its time

export class Timeline {
  constructor(run, world) {
    this.run = run;
    this.world = world;
    this.live = run.source === 'live';
    this.duration = run.duration;
    this.planned = run.attempts.find(a => a.ok)?.end ?? null;
    this.cards = this.makeCards();
    this.cardOf = Object.fromEntries(this.cards.map(c => [c.id, c]));
    this.trips = this.makeTrips();
    this.story = this.makeStory();
    this.boxes = [...new Set([
      ...this.cards.map(c => c.box).filter(b => b && world.isBox(b)),
      ...this.cards.map(c => c.node).filter(n => n && world.isBox(n)),
      ...Object.keys(this.trips),
    ])];
  }

  // ---- cards: one PICK, PLACE or INSPECT, made of a drive and the work at its end

  makeCards() {
    const { tasks, decisions } = this.run, by = Object.fromEntries(tasks.map(t => [t.key, t]));
    const steps = new Set(this.run.attempts.find(a => a.ok)?.steps.map(s => s.id) ?? []);
    const cards = [], owner = {};
    const add = (go, act) => {
      const id = (act ?? go).key.replace(/_(go|load|unload|check)$/, '');
      const card = { id, kind: act ? KIND[act.type] ?? 'REPORT' : 'GO', go, act, node: (act ?? go).node };
      card.box = act?.item ?? (card.kind === 'PICK' ? card.node : null);
      card.robot = act?.robot ?? go?.robot ?? null;
      for (const t of [go, act]) if (t) owner[t.key] = card;
      cards.push(card);
    };
    for (const t of tasks) if (t.type !== 'NAVIGATE_TO') {
      const go = t.deps.map(d => by[d]).find(d => d?.type === 'NAVIGATE_TO' && !owner[d.key]);
      add(t.type === 'REPORT_STATUS' ? null : go ?? null, t);
    }
    for (const t of tasks) if (!owner[t.key]) add(t, null);

    const patches = decisions.filter(d => d.kind === 'PATCH_DAG');
    for (const c of cards) {
      const keys = [c.go?.key, c.act?.key], deps = new Set([...(c.go?.deps ?? []), ...(c.act?.deps ?? [])].map(k => owner[k]?.id));
      deps.delete(c.id); deps.delete(undefined);
      c.deps = [...deps];
      const about = decisions.filter(d => keys.includes(d.step));
      const patched = steps.size > 0 && !steps.has(c.id) && this.run.source === 'recorded';
      c.added = c.act?.added ?? patched;
      c.made = patched ? patches.at(-1)?.t ?? this.planned : c.act?.made ?? this.planned ?? 0;
      c.tries = about.filter(d => d.kind === 'RETRY' && d.t <= (c.act?.end ?? Infinity)).map(d => d.t);
      c.end = c.act ? c.act.end : c.go?.end ?? null;
      const status = [c.go?.status, c.act?.status];
      if (status.includes('FAILED')) {
        const last = about.filter(d => d.kind !== 'RETRY').at(-1);
        c.failed = c.act?.failedAt ?? c.go?.failedAt ?? last?.seenAt ?? last?.t ?? this.duration - 6;
        c.robot ??= last?.robot ?? null;
      } else if (status.includes('CANCELED')) {
        const group = (c.act ?? c.go).group;
        const why = decisions.filter(d => d.kind !== 'RETRY' && d.step && by[d.step]?.group === group).at(-1);
        c.dropped = c.act?.failedAt ?? why?.t ?? decisions.at(-1)?.t ?? this.duration - 6;
      }
    }
    for (const c of cards) {
      const ready = Math.max(c.made, ...c.deps.map(id => { const d = cards.find(x => x.id === id); return d.end ?? Infinity; }));
      c.ready = ready;
      c.begun = c.go?.start ?? c.act?.start ?? null;
      // the log keeps the last start only; for a step that was tried again, the first one is when its robot set off
      if (c.tries.length && c.begun > c.tries[0] || c.failed && c.begun === null) c.begun = this.setsOff(c.robot, ready);
      c.work = c.act?.start ?? null;
      if (c.tries.length && c.go?.end && c.work > c.tries[0] && c.go.end < c.tries[0]) c.work = c.go.end;
    }
    // rows: below what it waits for, and below the robot's card before it
    const inOrder = cards.toSorted((a, b) => (a.begun ?? Infinity) - (b.begun ?? Infinity) || cards.indexOf(a) - cards.indexOf(b));
    const lane = {};
    for (let again = 0; again < 2; again++) for (const c of inOrder) {
      const above = c.deps.map(id => (cards.find(x => x.id === id).row ?? -1) + 1);
      const before = c.robot && again === 0 ? lane[c.robot] ?? 0 : c.row ?? 0;
      c.row = Math.max(0, ...above, before);
      if (c.robot && again === 0) lane[c.robot] = c.row + 1;
    }
    this.settleRows(inOrder);
    return cards;
  }

  // no two cards of one column in one row
  settleRows(cards) {
    const taken = new Set();
    for (const c of cards.toSorted((a, b) => a.row - b.row)) {
      const lane = c.robot ?? 'queue';
      const least = Math.max(0, ...c.deps.map(id => (cards.find(x => x.id === id)?.row ?? -1) + 1));
      c.row = Math.max(c.row, least);
      while (taken.has(`${lane}|${c.row}`)) c.row++;
      taken.add(`${lane}|${c.row}`);
    }
    this.rows = Math.max(0, ...cards.map(c => c.row + 1));
  }

  setsOff(robot, from) {
    const track = this.run.tracks[robot];
    if (!track) return from;
    for (const p of track) if (p[0] > from) {
      const [x, y] = this.pose(robot, from);
      if (Math.hypot(p[1] - x, p[2] - y) > 0.25) return Math.max(from, p[0] - 1);
    }
    return from;
  }

  cardAt(c, t) {
    if (t < c.made) return { state: 'hidden' };
    if (c.dropped != null && t >= c.dropped) return { state: 'dropped' };
    if (c.failed != null && t >= c.failed) return { state: 'failed' };
    if (c.end != null && t >= c.end) return { state: 'done' };
    if (c.work != null && t >= c.work && c.act) {
      return { state: 'work', part: c.act.end ? clamp((t - c.work) / (c.act.end - c.work), 0, 1) : null };
    }
    if (c.begun != null && t >= c.begun) {
      const to = c.go?.end ?? c.failed;
      return { state: 'go', part: to ? this.driven(c.robot, c.begun, to, t) : null };
    }
    return { state: t >= c.ready ? 'next' : 'wait' };
  }

  // how much of a drive is behind the robot, by distance
  driven(robot, from, to, t) {
    const all = this.metres(robot, to) - this.metres(robot, from);
    return all > 0.3 ? clamp((this.metres(robot, t) - this.metres(robot, from)) / all, 0, 1) : clamp((t - from) / (to - from || 1), 0, 1);
  }

  metres(robot, t) {
    const track = this.run.tracks[robot];
    if (!track) return 0;
    this.sums ??= {};
    const sum = this.sums[robot] ??= track.reduce((s, p, i) => (s.push(i ? s[i - 1] + Math.hypot(p[1] - track[i - 1][1], p[2] - track[i - 1][2]) : 0), s), []);
    const i = find(track, t);
    if (i < 0) return 0;
    const [x, y] = this.pose(robot, t);
    return sum[i] + Math.hypot(x - track[i][1], y - track[i][2]);
  }

  pose(robot, t) {
    const track = this.run.tracks[robot];
    if (!track?.length) { const h = this.world.robots[robot].home; return [h[0], h[1], 0]; }
    const i = find(track, t);
    if (i < 0) return track[0].slice(1);
    if (i >= track.length - 1) return track.at(-1).slice(1);
    const a = track[i], b = track[i + 1], f = (t - a[0]) / (b[0] - a[0] || 1);
    return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, wrap(a[3] + wrap(b[3] - a[3]) * f)];
  }

  // ---- boxes: who carries one when, and where it ends

  makeTrips() {
    const trips = {}, down = {};
    // what earlier live missions moved since Gazebo opened: boxes are where those left them
    for (const { type, node, box, robot } of this.run.before ?? []) {
      if (!this.world.isBox(box)) continue;
      const list = trips[box] ??= [];
      if (type === 'WAIT_FOR_LOAD') list.push({ robot, from: -2e4, to: Infinity });
      else if (list.length) {
        const n = down[node] ?? 0;
        down[node] = n + 1;
        Object.assign(list.at(-1), { to: -1e4, put: { node }, spot: dropSpot(this.world, node, box, n), belt: node === 'dock', nth: n });
      }
    }
    const order = this.cards.filter(c => c.box && c.work != null).toSorted((a, b) => a.work - b.work);
    for (const c of order) {
      const list = trips[c.box] ??= [], span = (c.act.end ?? Infinity) - c.work;
      const at = share => (Number.isFinite(span) ? c.work + span * share : Infinity);
      if (c.kind === 'PICK') { if (c.failed == null && c.dropped == null) list.push({ robot: c.robot, from: at(GRIP), to: Infinity, pick: c }); }
      else if (c.kind === 'PLACE' && list.length) {
        const n = down[c.node] ?? 0;
        if (c.act.end) down[c.node] = n + 1;
        Object.assign(list.at(-1), { to: at(LET_GO), put: c, spot: c.act.putAt ?? dropSpot(this.world, c.node, c.box, n), belt: c.node === 'dock', nth: n });
      }
    }
    return trips;
  }

  boxAt(id, t) {
    const home = this.world.boxes[id].pos;
    let rest = { pos: home.slice(0, 3), yaw: home[3], state: 'home' };
    for (const trip of this.trips[id] ?? []) {
      if (t < trip.from) return rest;
      if (t < trip.to) return { state: 'held', robot: trip.robot };
      rest = { pos: trip.spot, yaw: this.world.boxes[trip.put.node]?.pos[3] ?? 0, state: 'down', on: trip.put.node };
      if (trip.belt) {
        // along the belt, then to its own place on the truck bed
        const [x, y, z] = truckSlot(trip.nth), at = Math.min(y, BELT.start[1] + BELT.speed * (t - trip.to));
        const in_ = clamp((at - BELT.end) / (y - BELT.end), 0, 1), h = this.world.boxes[id].size[2] / 2;
        rest = { ...rest, yaw: Math.PI / 2, pos: [BELT.start[0] + (x - BELT.start[0]) * in_, at, 0.63 + (z - 0.63) * in_ + h], state: in_ ? 'truck' : 'belt' };
      }
    }
    return rest;
  }

  // ---- robots

  robotAt(id, t) {
    const [x, y, yaw] = this.pose(id, t);
    const [x0, y0] = this.pose(id, t - 0.8), [x1, y1] = this.pose(id, t + (this.live ? 0 : 0.8));
    const moving = Math.hypot(x1 - x0, y1 - y0) > 0.12;
    const r = { id, x, y, yaw, moving, holding: null, card: null, part: 0, mood: 'idle', text: 'Free' };
    for (const box in this.trips) for (const trip of this.trips[box]) if (trip.robot === id && t >= trip.from && t < trip.to) r.holding = box;
    for (const c of this.cards) {
      if (c.robot !== id) continue;
      const now = this.cardAt(c, t);
      if (now.state === 'go' || now.state === 'work') { r.card = c; r.stage = now.state; r.part = now.part; }
    }
    const place = r.card && this.world.placeName(r.card.node), label = r.card?.box && this.world.label(r.card.box);
    const says = (mood, text) => Object.assign(r, { mood, text });
    const deciding = this.run.decisions.find(d => d.robot === id && t >= (d.seenAt ?? d.t - 4) && t < d.t);
    const asks = this.openQuestion(t);
    if (this.run.out[id] != null && t >= this.run.out[id]) return says('off', 'Out of service');
    if (asks && asks.robot === id) return says('ask', 'Waits for an answer');
    if (deciding) return says('stuck', 'Stuck, asking what to do');
    if (this.live && this.run.status === 'PLANNED' && this.cards.some(c => c.robot === id && c.failed != null && t >= c.failed)) return says('stuck', 'Stuck, asking what to do');
    if (this.run.status === 'ESCALATED' && this.cards.some(c => c.robot === id && c.failed != null && t >= c.failed) && !r.card) return says('stuck', 'Stopped, needs a person');
    if (r.card && r.stage === 'go') {
      if (moving) return says('drive', r.holding ? `Carries ${this.world.label(r.holding)} to ${place}` : `Drives to ${place}`);
      return says('wait', 'Waits for the way to clear');
    }
    if (r.card) return says('work', { PICK: `Picks up ${label}`, PLACE: `Puts ${label} down`, INSPECT: `Checks ${place}` }[r.card.kind] ?? 'Reports');
    if (t > this.finish && this.run.status === 'COMPLETED' && this.cards.some(c => c.robot === id && c.end)) return says('happy', 'Done');
    if (moving) return says('drive', r.holding ? `Moves aside with ${this.world.label(r.holding)}` : 'Goes to a waiting spot');
    if (r.holding) return says('wait', `Holds ${this.world.label(r.holding)}, waits its turn`);
    return r;
  }

  // where the robot goes next, from here to the end of its drive
  route(id, t) {
    const c = this.cards.find(x => x.robot === id && this.cardAt(x, t).state === 'go');
    if (!c || !this.run.tracks[id]) return null;
    const to = c.go?.end ?? c.failed;
    const goal = this.world.stand(c.node);
    if (!to || this.live) return goal ? { points: null, goal, node: c.node } : null;
    const points = [this.pose(id, t).slice(0, 2), ...this.run.tracks[id].filter(p => p[0] > t && p[0] < to).map(p => p.slice(1, 3)), this.pose(id, to).slice(0, 2)];
    return { points, goal, node: c.node };
  }

  trail(id, t, seconds = 14) {
    const out = [];
    for (let s = Math.max(0, t - seconds); s <= t; s += 1) out.push(this.pose(id, s).slice(0, 2));
    return out;
  }

  // ---- what happened, in words

  get finish() {
    if (this.live && GOING.includes(this.run.status)) return Infinity;
    if (this.run.status === 'CUT') return this.duration - 0.2;
    this.finish_ ??= Math.max(0, ...this.cards.map(c => c.end ?? c.failed ?? 0), ...this.run.decisions.map(d => d.t), ...this.run.attempts.map(a => a.end));
    return this.finish_;
  }

  openQuestion(t) {
    const asked = this.run.answers.filter(a => a.t <= t).at(-1);
    if (asked?.kind !== 'QUESTION') return null;
    const d = this.run.decisions.filter(x => x.kind === 'ASK_PERSON' && x.robot && x.t <= t + 1).at(-1);
    return { ...asked, robot: asked.robot ?? d?.robot };
  }

  makeStory() {
    const { run, world } = this, out = [];
    const say = (t, type, text, more = {}) => t != null && Number.isFinite(t) && out.push({ t, type, text, ...more });
    say(0, 'sent', 'Mission sent');
    run.attempts.forEach((a, i) => {
      if (a.refused) return say(a.end, 'refused', 'Refused', { detail: a.refused, raw: a.raw });
      say(a.end, a.ok ? 'plan' : 'back', a.ok ? `Plan ${run.attempts.length > 1 ? i + 1 : ''} accepted`.replace('  ', ' ') : `Plan ${i + 1} sent back`, {
        detail: a.ok ? a.summary : a.errors.join(' '), raw: a.raw,
      });
    });
    for (const n of run.notes ?? []) say(this.planned ?? 0, n.kind === 'unread' ? 'missed' : 'note', noteText(n, world));
    for (const x of run.rejected ?? []) say(this.planned ?? 0, 'note', `${world.label(x.item)} stays: ${x.reason}`);
    for (const c of this.cards) {
      const label = c.box && world.label(c.box), place = world.placeName(c.node), robot = c.robot;
      if (c.end == null) continue;
      if (c.kind === 'PICK') say(c.end, 'pick', `has ${label}`, { robot });
      if (c.kind === 'PLACE') say(c.end, 'put', c.node === 'dock' ? `put ${label} on the dock belt` : `put ${label} ${world.isBox(c.node) ? 'on' : 'at'} ${place}`, { robot });
      if (c.kind === 'INSPECT') say(c.end, 'look', `checked ${place}`, { robot });
    }
    for (const id in run.out) say(run.out[id], 'fail', 'is out of service', { robot: id });
    for (const b of run.blocks) say(b.t, 'block', 'An obstacle appears on the floor', { spot: b });
    for (const d of run.decisions) {
      if (d.kind === 'ASK_PERSON') continue;
      say(d.t, { RETRY: 'retry', PATCH_DAG: 'plan', ESCALATE: 'fail' }[d.kind] ?? 'note', { RETRY: 'Try again', PATCH_DAG: 'New plan', ESCALATE: 'A person is called' }[d.kind] ?? d.kind, {
        detail: d.plain ?? d.reason, reason: d.reason !== d.plain ? d.reason : null, picture: d.picture, about: d.robot,
      });
    }
    let asked = 0;
    for (const a of run.answers) {
      if (a.kind === 'QUESTION') {
        const d = run.decisions.filter(x => x.kind === 'ASK_PERSON')[asked++];
        const robot = a.robot ?? this.openQuestion(a.t)?.robot;
        say(a.t, 'ask', robot ? 'asks a person' : 'Claude asks', { robot, detail: d?.plain ?? a.text.replaceAll('**', ''), reason: d?.plain ? a.text : null, picture: d?.picture });
      } else say(a.t, 'answer', 'You answer', { detail: `“${a.text}”` });
    }
    const last = { COMPLETED: ['end', 'Mission complete'], COMPLETED_PARTIAL: ['end', 'Mission complete, with boxes left out'], ESCALATED: ['fail', 'Stopped. It needs a person'], TIMED_OUT: ['fail', 'Ran out of time'], CANCELED: ['fail', 'Canceled'], CUT: ['fail', 'Gazebo was closed'] }[run.status];
    if (last && run.status !== 'REJECTED') say(this.finish + 0.1, last[0], last[1], { last: true });
    return out.sort((a, b) => a.t - b.t);
  }

  at(t) {
    return {
      t,
      cards: Object.fromEntries(this.cards.map(c => [c.id, this.cardAt(c, t)])),
      robots: this.world.robotIds.map(id => this.robotAt(id, t)),
      over: t >= this.finish && !GOING.includes(this.run.status),
    };
  }
}

export function noteText(n, world) {
  const place = world.placeName;
  return {
    fallback: () => `If ${place(n.from)} is closed: ${place(n.to)} instead`,
    instead: () => `${world.label(n.box)} cannot be moved, so the mission’s second choice is used`,
    unread: () => `Not understood and left out: “${n.text}”`,
    chose: () => `Either box will do: ${world.label(n.box)}`,
    picked: () => `${n.n} of the ${n.of} boxes that can move from ${n.from}`,
    floor: () => 'In Gazebo the arms cannot yet put a box from the floor back on a shelf (hard mission H03)',
  }[n.kind]?.() ?? '';
}

// index of the last point at or before t, -1 before the first
function find(track, t) {
  let lo = -1, hi = track.length;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (track[mid][0] <= t) lo = mid; else hi = mid; }
  return lo;
}

export const clock = s => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, '0')}`;
