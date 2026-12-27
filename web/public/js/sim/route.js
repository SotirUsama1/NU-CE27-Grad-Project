// Routes over the project's own lane graph, in space and time: a robot's route keeps clear of where every other robot
// is at each moment, so two robots never stand on the same floor.

export const CLEAR = 1.3; // m between two robots' centres
const SPEED = { husky1: 0.62, mir1: 0.62, jackal1: 0.7 }; // m/s, about what the recorded runs drive on open floor

export class Lanes {
  constructor(world) {
    this.world = world;
    this.at = {};
    this.next = {};
    const { nodes, edges } = world.lanes;
    for (const [id, x, y] of nodes) { this.at[id] = [x, y]; this.next[id] = []; }
    for (const [a, b] of edges) this.join(nodes[a][0], nodes[b][0]);
    for (const [id, box] of Object.entries(world.boxes)) {
      if (!box.stand) continue;
      this.at[id] = box.stand.slice(0, 2);
      this.next[id] = [];
      const near = box.join?.length ? box.join.map(i => nodes[i][0]) : [this.nearest(box.stand)];
      near.forEach(n => this.join(id, n));
    }
    this.at.dock = world.stand('dock').slice(0, 2);
  }

  join(a, b) {
    const d = Math.hypot(this.at[a][0] - this.at[b][0], this.at[a][1] - this.at[b][1]);
    this.next[a].push([b, d]);
    this.next[b].push([a, d]);
  }

  nearest([x, y]) {
    let best = null, far = Infinity;
    for (const [id, px, py] of this.world.lanes.nodes) {
      const d = (px - x) ** 2 + (py - y) ** 2;
      if (d < far) { far = d; best = id; }
    }
    return best;
  }

  // metres from one place to another by lane, not looking at other robots; Infinity when there is no way
  length(from, to, shut = []) {
    const done = new Map([[from, 0]]), queue = [[0, from]];
    const free = id => !shut.some(p => Math.hypot(this.at[id][0] - p[0], this.at[id][1] - p[1]) < CLEAR);
    while (queue.length) {
      const [d, id] = pop(queue);
      if (id === to) return d;
      if (d > done.get(id)) continue;
      for (const [n, w] of this.next[id]) {
        const sum = d + w;
        if (sum < (done.get(n) ?? Infinity) && free(n)) { done.set(n, sum); push(queue, [sum, n]); }
      }
    }
    return Infinity;
  }

  // [[t, x, y], ...] from one place to another starting at t0, or null. others: functions t -> [x, y]
  plan(robot, from, to, t0, others, horizon = 260) {
    const speed = SPEED[robot], goal = this.at[to], start = `${from}|0`;
    const clear = (x, y, t) => others.every(p => { const [ox, oy] = p(t); return Math.hypot(ox - x, oy - y) >= CLEAR; });
    // robots that stand still for good: when they shut every way, there is nothing to search for
    const still = others.map(p => [p(t0), p(t0 + horizon)]).filter(([a, b]) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.05).map(([a]) => a);
    if (still.length && this.length(from, to, still.filter(p => Math.hypot(this.at[from][0] - p[0], this.at[from][1] - p[1]) >= CLEAR)) === Infinity) return null;
    if (others.some(p => { const [x, y] = p(t0 + horizon * 4); return Math.hypot(x - goal[0], y - goal[1]) < CLEAR; })) return null;
    const best = new Map([[start, 0]]), back = new Map(), queue = [[this.guess(from, goal) / speed, 0, from, start]];
    const parked = t => { for (let s = 0; s < horizon; s += 2) if (!clear(goal[0], goal[1], t + s)) return false; return true; };
    let budget = 14000;
    while (queue.length && budget-- > 0) {
      const [, g, id, key] = pop(queue);
      if (g > (best.get(key) ?? Infinity)) continue;
      if (id === to && parked(t0 + g)) {
        const path = [];
        for (let k = key; k; k = back.get(k)) { const [n] = k.split('|'); path.push([t0 + best.get(k), ...this.at[n]]); }
        return path.reverse();
      }
      const [x, y] = this.at[id];
      const go = (n, cost) => {
        const time = g + cost, k = `${n}|${Math.round(time)}`;
        if (time > horizon || time >= (best.get(k) ?? Infinity)) return;
        best.set(k, time); back.set(k, key);
        push(queue, [time + this.guess(n, goal) / speed, time, n, k]);
      };
      if (clear(x, y, t0 + g + 1)) go(id, 1);
      for (const [n, d] of this.next[id]) {
        const [nx, ny] = this.at[n], parts = Math.max(1, Math.ceil(d / 0.4));
        let ok = true;
        for (let i = 1; i <= parts && ok; i++) {
          const f = i / parts, px = x + (nx - x) * f, py = y + (ny - y) * f, t = t0 + g + (d * f) / speed;
          // two robots that already stand close may still drive apart
          ok = others.every(p => {
            const [ox, oy] = p(t), gap = Math.hypot(ox - px, oy - py);
            return gap >= CLEAR || (g < 4 && gap > Math.hypot(ox - x, oy - y));
          });
        }
        if (ok) go(n, Math.max(d / speed, 0.05));
      }
    }
    return null;
  }

  guess(id, goal) { return Math.hypot(this.at[id][0] - goal[0], this.at[id][1] - goal[1]); }
}

// a small binary heap on the first number of each entry
function push(heap, item) {
  let i = heap.push(item) - 1;
  while (i) {
    const up = (i - 1) >> 1;
    if (heap[up][0] <= item[0]) break;
    heap[i] = heap[up]; i = up;
  }
  heap[i] = item;
}

function pop(heap) {
  const top = heap[0], item = heap.pop();
  if (!heap.length) return top;
  let i = 0;
  for (;;) {
    let kid = 2 * i + 1;
    if (kid >= heap.length) break;
    if (kid + 1 < heap.length && heap[kid + 1][0] < heap[kid][0]) kid++;
    if (heap[kid][0] >= item[0]) break;
    heap[i] = heap[kid]; i = kid;
  }
  heap[i] = item;
  return top;
}
