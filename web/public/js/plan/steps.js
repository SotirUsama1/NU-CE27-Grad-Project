// Compact plan steps (PICK, PLACE, INSPECT) and the primitive tasks the dispatcher runs, as the backend expands them.

const short = id => id.replace(/^box_/, '').replace('_', '');

export const lastPlaces = steps => {
  const ends = {};
  for (const s of steps) if (s.do === 'PLACE') ends[s.box] = s.at;
  return ends;
};

// groups of boxes that end on each other's spots, in order: a box, the box whose spot it takes, ...
export function circles(steps) {
  const ends = lastPlaces(steps), found = [], seen = new Set();
  for (const start in ends) {
    const path = [];
    let box = start;
    while (box in ends && !path.includes(box) && !seen.has(box)) {
      path.push(box);
      box = ends[box].replace(/^slot:/, '');
    }
    if (path.length > 1 && path.includes(box)) found.push(path.slice(path.indexOf(box)));
    path.forEach(b => seen.add(b));
  }
  return found;
}

export const move = (box, at, { pickAfter = [], putAfter = [], tag = '' } = {}) => [
  { id: `pick_${short(box)}${tag}`, do: 'PICK', box, after: pickAfter },
  { id: `place_${short(box)}${tag}`, do: 'PLACE', box, at, after: putAfter },
];

// More boxes trade places than there are robots to hold them: one waits at staging while the others move up.
export function viaStaging(circle, before = [], rest = 'staging') {
  const [first, ...others] = circle; // first goes to others[0]'s spot
  const steps = [];
  const add = (box, at, pickAfter, tag) => { const pair = move(box, at, { pickAfter, tag }); steps.push(...pair); return pair[1].id; };
  let last = add(first, rest, before, '_aside');
  for (const box of [...others].reverse()) {
    const at = others.indexOf(box) === others.length - 1 ? first : others[others.indexOf(box) + 1];
    last = add(box, `slot:${at}`, [last], '');
  }
  add(first, `slot:${others[0]}`, [last], '_back');
  return steps;
}

export function expand(plan) {
  const tasks = [], previous = {}, where = {};
  const last = { PICK: 'load', PLACE: 'unload', INSPECT: 'check' };
  const ends = Object.fromEntries(plan.steps.map(s => [s.id, `${s.id}_${last[s.do]}`]));
  for (const s of plan.steps) {
    const waits = (s.after ?? []).map(a => ends[a]);
    const chain = s.box && previous[s.box] ? [previous[s.box]] : [];
    const node = s.do === 'PICK' ? where[s.box] ?? s.box : s.at.replace(/^slot:/, '');
    const group = s.box ? `cargo_${s.box}` : `inspect_${s.id}`;
    const cap = s.box ? 'CARRY' : 'INSPECT';
    const base = { robot: null, status: 'PENDING', start: null, end: null, group, cap, node };
    tasks.push({ ...base, key: `${s.id}_go`, type: 'NAVIGATE_TO', item: null, deps: [...new Set([...chain, ...waits])] });
    tasks.push({
      ...base, key: ends[s.id], item: s.box ?? null, deps: [`${s.id}_go`],
      type: { PICK: 'WAIT_FOR_LOAD', PLACE: 'WAIT_FOR_UNLOAD', INSPECT: 'INSPECT_ZONE' }[s.do],
    });
    if (s.box) previous[s.box] = ends[s.id];
    if (s.do === 'PLACE') where[s.box] = node;
  }
  return tasks;
}
