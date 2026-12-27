import { planMission } from '../js/plan/parse.js';
import { ancestors } from '../js/plan/check.js';
import { lastPlaces } from '../js/plan/steps.js';
const id = l => `box_${l.toLowerCase().replace('-', '_')}`;
// null when the plan is right, else what is wrong with it
export function judge(text, want, world) {
  const got = planMission(text, world);
  if ('no' in want) return got.refused ? (got.refused.includes(want.no) ? null : `refused, but: ${got.refused}`) : `should be refused; planned ${got.plan.summary}`;
  if (got.refused) return `refused: ${got.refused}`;
  const steps = got.plan.steps, ends = lastPlaces(steps), waits = ancestors(steps);
  const clean = Object.fromEntries(Object.entries(ends).map(([b, at]) => [world.label(b), at.startsWith('slot:') ? world.label(at.slice(5)) : at]));
  const sorted = o => JSON.stringify(Object.entries(o).sort());
  if (want.ends && sorted(want.ends) !== sorted(clean)) return `ends ${sorted(clean)}`;
  if (want.n) { const c = {}; Object.values(clean).forEach(a => { c[a] = (c[a] ?? 0) + 1; }); if (sorted(c) !== sorted(want.n)) return `counts ${sorted(c)}`; }
  const step = (kind, l) => steps.find(s => s.do === kind && s.box === id(l)).id;
  for (const [a, b] of want.put ?? []) if (!waits[step('PLACE', b)].has(step('PLACE', a))) return `${b} does not wait for ${a}`;
  for (const [a, b] of want.free ?? []) if (waits[step('PLACE', b)].has(step('PLACE', a)) || waits[step('PLACE', a)].has(step('PLACE', b))) return `${a} and ${b} should be free`;
  for (const [a, b] of want.pick ?? []) if (!waits[step('PICK', b)].has(step('PLACE', a))) return `${b} is picked before ${a} is down`;
  if (want.checks && String(steps.filter(s => s.do === 'INSPECT').map(s => s.at)) !== want.checks) return `checks ${steps.filter(s => s.do === 'INSPECT').map(s => s.at)}`;
  if (want.last || want.free_check) {
    const c = steps.find(s => s.do === 'INSPECT' && s.at === (want.last ?? want.free_check)), downs = steps.filter(s => s.do === 'PLACE');
    if (!c) return 'no check';
    if (want.last && !downs.every(p => waits[c.id].has(p.id))) return 'the check does not wait for the delivery';
    if (want.free_check && downs.some(p => waits[c.id].has(p.id) || waits[p.id].has(c.id))) return 'the check should be free';
  }
  if (want.check) { const c = steps.find(s => s.do === 'INSPECT' && s.at === want.check); if (!c) return 'no check'; const p = steps.find(s => s.do === 'PLACE'); if (p && !waits[p.id].has(c.id)) return 'delivery does not wait for the check'; }
  return null;
}
