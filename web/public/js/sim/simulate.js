// A preview of a mission: the plan is handed out to the robots the way the dispatcher does it (free robot, work whose
// waits are over, one box at a time) and driven over the lane graph. The result has the shape of a recorded run, so
// the same screen plays both. Pick and put-down times are the medians of the recorded Gazebo runs.

import { expand } from '../plan/steps.js';
import { ancestors } from '../plan/check.js';
import { planMission } from '../plan/parse.js';
import { CLEAR, Lanes } from './route.js';
import { dropSpot, wrap } from '../world.js';

const TICK = 0.5, LIMIT = 3600, THINK = 1.6;
let lanes = null;

export function preview(text, world) {
  lanes ??= new Lanes(world);
  const planned = planMission(text, world);
  let at = 0.6;
  const attempts = planned.attempts.map(a => {
    const timed = { ...a, start: at, end: at + THINK, refused: a.refused ?? null };
    at += THINK + 1.2;
    return timed;
  });
  const run = {
    id: 'preview', source: 'preview', title: 'Preview', text, model: 'Built-in rules', attempts, notes: planned.notes, rejected: planned.rejected,
    decisions: [], answers: [], blocks: [], out: {}, refusal: planned.refused, date: null,
  };
  if (planned.refused) return { ...run, status: 'REJECTED', tasks: [], tracks: still(world, at + 2), duration: at + 2 };
  return { ...run, ...drive(planned.plan, world, attempts.at(-1).end + 0.6) };
}

const still = (world, end) => Object.fromEntries(world.robotIds.map(id => [id, [[0, ...world.robots[id].home, 0], [end, ...world.robots[id].home, 0]]]));

function drive(plan, world, t0) {
  const tasks = expand(plan), task = Object.fromEntries(tasks.map(t => [t.key, t]));
  const waits = ancestors(plan.steps), last = { PICK: 'load', PLACE: 'unload', INSPECT: 'check' };
  const cards = plan.steps.map((s, order) => ({ ...s, order, go: task[`${s.id}_go`], act: task[`${s.id}_${last[s.do]}`], robot: null, done: false }));
  const card = Object.fromEntries(cards.map(c => [c.id, c]));
  const robots = world.robotIds.map(id => ({
    id, node: `wait_${id}`, path: [[0, ...world.robots[id].home]], track: [[0, ...world.robots[id].home, 0]],
    phase: 'idle', until: 0, want: null, holding: null, job: null, tried: -9, pause: 2, since: t0, waitFor: null,
  }));
  const dropped = {};
  let t = t0, ended = null;

  const where = (r, time) => along(r.path, time);
  const others = r => robots.filter(o => o !== r).map(o => time => where(o, time));
  const ready = c => c.go.deps.every(d => task[d].status === 'COMPLETED');
  const free = r => r.phase === 'idle' || r.phase === 'park';
  const able = (r, c) => (c.do === 'INSPECT' ? world.robots[r.id].inspects : world.carriers(c.box).includes(r.id));

  // The last free carrier does not take a box whose put-down waits for a box nobody holds yet.
  const safe = (r, c) => {
    if (c.do !== 'PICK') return true;
    const put = cards.find(p => p.do === 'PLACE' && p.box === c.box && p.order > c.order);
    const open = [...waits[put.id]].map(id => card[id]).filter(p => !p.done && p.box !== c.box && !p.robot);
    if (!open.length) return true;
    return open.every(p => p.do === 'INSPECT' || robots.some(o => o !== r && ((!o.want && free(o) && !o.holding && able(o, p)) || o.holding === p.box)));
  };

  const start = (r, to, path, phase) => {
    r.path = path; r.node = to; r.phase = phase; r.until = path.at(-1)[0]; r.waitFor = null;
  };
  const send = (r, to, phase) => {
    const path = lanes.plan(r.id, r.node, to, t, others(r));
    if (path) start(r, to, path, phase);
    return !!path;
  };
  const target = c => (c.do === 'PICK' ? (dropped[c.box] ?? c.box) : c.at.replace(/^slot:/, ''));
  const stepAside = (r, awayFrom) => {
    const spots = Object.keys(world.places).filter(p => p.startsWith('wait_'))
      .filter(p => robots.every(o => o === r || gap(lanes.at[p], where(o, t + 400)) > CLEAR + 0.3))
      .filter(p => !awayFrom || gap(lanes.at[p], lanes.at[awayFrom]) > 2)
      .map(p => [lanes.length(r.node, p), p]).sort((a, b) => a[0] - b[0]);
    return spots.slice(0, 5).some(([, p]) => p !== r.node && send(r, p, 'park'));
  };

  for (; t < LIMIT; t += TICK) {
    for (const r of robots) {
      if (r.phase === 'idle' || t < r.until) continue;
      if (r.phase === 'go') {
        finish(r.job.go, t);
        begin(r.job.act, r, t);
        r.phase = 'act';
        r.until = t + seconds(r.job, world);
      } else if (r.phase === 'act') {
        const c = r.job;
        if (c.do === 'PLACE') { c.act.putAt = dropSpot(world, c.at, c.box, Object.values(dropped).filter(p => p === c.at).length); dropped[c.box] = target(c); }
        finish(c.act, t);
        c.done = true;
        r.holding = c.do === 'PICK' ? c.box : c.do === 'PLACE' ? null : r.holding;
        r.job = null; r.phase = 'idle'; r.since = t;
      } else { r.phase = 'idle'; r.since = t; }
    }
    if (cards.every(c => c.done) && ended === null) ended = t;
    if (ended !== null && (t > ended + 45 || (robots.every(r => r.phase === 'idle' && r.node.startsWith('wait_')) && t > ended + 4))) break;

    // hand out: a robot with a box goes on with that box; the others take the first work that is ready
    for (const r of robots) if (r.holding && !r.want && r.phase !== 'go' && r.phase !== 'act') {
      const next = cards.find(c => c.do === 'PLACE' && c.box === r.holding && !c.done && !c.robot);
      if (next && ready(next)) { next.robot = r.id; r.want = next; r.tried = -9; }
    }
    for (const c of cards) {
      if (c.robot || c.do === 'PLACE' || !ready(c)) continue;
      const pick = robots.filter(r => free(r) && !r.want && !r.holding && able(r, c) && safe(r, c))
        .map(r => [lanes.length(r.node, target(c)), r]).sort((a, b) => a[0] - b[0])[0]?.[1];
      if (pick) { c.robot = pick.id; pick.want = c; pick.tried = -9; }
    }

    for (const r of robots) {
      if (!r.want || r.phase !== 'idle' || t - r.tried < r.pause) continue;
      if (r.waitFor && r.waitFor.want && r.waitFor.phase === 'idle' && t - r.gaveWay < 90) continue; // it stepped aside for that one
      r.tried = t;
      const c = r.want, to = target(c);
      if (r.node === to || send(r, to, 'go')) {
        if (r.node === to && r.phase === 'idle') { r.path = [[t, ...lanes.at[to]]]; r.until = t; r.phase = 'go'; }
        begin(c.go, r, t);
        r.job = c; r.want = null; r.phase = 'go'; r.pause = 2;
        continue;
      }
      r.pause = Math.min(r.pause * 1.6, 8); // a way that is shut now is seldom open two seconds later
      const parked = robots.filter(o => o !== r && o.phase === 'idle');
      const inWay = parked.find(o => gap(where(o, t), lanes.at[to]) < CLEAR)
        ?? parked.find(o => lanes.length(r.node, to, parked.map(p => where(p, t))) === Infinity
          && lanes.length(r.node, to, parked.filter(p => p !== o).map(p => where(p, t))) < Infinity)
        ?? parked.toSorted((a, b) => gap(where(a, t), where(r, t)) - gap(where(b, t), where(r, t)))[0];
      if (!inWay) continue;
      const loser = inWay.want && inWay.want.order < c.order ? r : inWay;
      const winner = loser === r ? inWay : r;
      if (stepAside(loser, target(winner.want))) { loser.waitFor = winner; loser.gaveWay = t; loser.tried = t; }
      else if (stepAside(winner, null)) { winner.waitFor = loser; winner.gaveWay = t; }
    }

    // nothing to do: leave the aisle
    for (const r of robots) {
      if (r.phase !== 'idle' || r.want || r.holding || r.node.startsWith('wait_') || t - r.since < 2 || t - r.tried < 3) continue;
      r.tried = t;
      if (!send(r, `wait_${r.id}`, 'park')) stepAside(r, null);
    }
    for (const r of robots) if (r.path.at(-1)[0] >= t && r.path !== r.drawn) { r.drawn = r.path; r.track.push(...smooth(r, world)); }
  }

  const end = (ended ?? t) + 5;
  for (const r of robots) {
    const [x, y] = where(r, end), yaw = r.track.at(-1)[3];
    r.track = r.track.filter(p => p[0] < end);
    r.track.push([end, x, y, yaw]);
  }
  return {
    tasks, duration: end, status: ended === null ? 'TIMED_OUT' : 'COMPLETED',
    tracks: Object.fromEntries(robots.map(r => [r.id, r.track.map(p => p.map(v => Math.round(v * 100) / 100))])),
  };
}

const gap = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const begin = (task, r, t) => { task.start = t; task.robot = r.id; task.status = 'CLAIMED'; };
const finish = (task, t) => { task.end = t; task.status = 'COMPLETED'; };

function seconds(c, world) {
  const s = world.typical;
  if (c.do === 'PICK') return s.pick;
  if (c.do === 'INSPECT') return 12;
  return c.at.startsWith('slot:') ? s.shelf : c.at === 'dock' ? s.dock : s.floor;
}

export function along(path, t) {
  if (t <= path[0][0]) return [path[0][1], path[0][2]];
  if (t >= path.at(-1)[0]) return [path.at(-1)[1], path.at(-1)[2]];
  let i = 1;
  while (path[i][0] < t) i++;
  const a = path[i - 1], b = path[i], f = (t - a[0]) / (b[0] - a[0] || 1);
  return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

// rounded corners and a heading that turns at a robot's pace; at the end it faces the shelf or the belt
function smooth(r, world) {
  const path = r.path, from = path[0][0], to = path.at(-1)[0], out = [];
  let yaw = r.track.at(-1)[3];
  const turn = (goal, dt) => { const d = wrap(goal - yaw); yaw = wrap(yaw + Math.sign(d) * Math.min(Math.abs(d), 1.6 * dt)); };
  const mean = t => {
    const w = Math.min(1, t - from, to - t);
    let x = 0, y = 0;
    for (let k = -2; k <= 2; k++) { const p = along(path, t + (k / 2) * w); x += p[0] / 5; y += p[1] / 5; }
    return [x, y];
  };
  let before = mean(from);
  out.push([from, ...before, yaw]);
  for (let t = from + 0.5; t < to; t += 0.5) {
    const p = mean(t), d = gap(p, before);
    if (d > 0.04) turn(Math.atan2(p[1] - before[1], p[0] - before[0]), 0.5);
    out.push([t, ...p, yaw]);
    before = p;
  }
  const face = world.stand(r.node)[2];
  out.push([to, ...along(path, to), yaw]);
  if (r.phase !== 'park') for (let t = 0.5; t <= 2.5; t += 0.5) { turn(face, 0.5); out.push([to + t, ...along(path, to), yaw]); }
  return out;
}
