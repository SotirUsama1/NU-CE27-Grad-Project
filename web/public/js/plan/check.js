// The checks a plan has to pass before any robot moves: the ones the backend makes on a compact plan
// (stores/agents/compact) and on who can hold what (cargo_holding.py). Each error says what to change.

import { circles } from './steps.js';

// every step each step waits for, directly or not: its `after` and the box's previous step
export function ancestors(steps) {
  const direct = {}, last = {};
  for (const s of steps) {
    direct[s.id] = [...(s.after ?? []), ...(s.box && last[s.box] ? [last[s.box]] : [])];
    if (s.box) last[s.box] = s.id;
  }
  const found = {};
  for (const id in direct) {
    const seen = new Set(), todo = [...direct[id]];
    while (todo.length) {
      const next = todo.pop();
      if (!seen.has(next)) { seen.add(next); todo.push(...(direct[next] ?? [])); }
    }
    found[id] = seen;
  }
  return found;
}

export function checkPlan(plan, world) {
  if (plan.refused) return [];
  const errors = [], ids = new Set(), holding = {}, filled = {};
  const waits = ancestors(plan.steps);
  const name = world.label;
  for (const s of plan.steps) {
    if (ids.has(s.id)) errors.push(`Step id “${s.id}” is used twice.`);
    ids.add(s.id);
    if (waits[s.id].has(s.id)) errors.push(`Step “${s.id}” waits for itself.`);
    if (s.do === 'PICK') {
      if (holding[s.box]) errors.push(`${name(s.box)} is picked up twice without being put down.`);
      if (!world.carriers(s.box).length) errors.push(`No robot can carry ${name(s.box)}: ${world.whyNot(s.box)}.`);
      holding[s.box] = s.id;
    }
    if (s.do === 'PLACE') {
      if (!holding[s.box]) errors.push(`${name(s.box)} is put down but never picked up.`);
      delete holding[s.box];
      if (s.at.startsWith('slot:')) {
        const other = s.at.slice(5);
        const pick = plan.steps.find(p => p.do === 'PICK' && p.box === other);
        const level = world.boxes[other].level, able = world.carriers(s.box);
        if (able.length && level && !able.some(r => world.robots[r].levels.includes(level))) {
          errors.push(`${able.join(' and ')} can lift ${name(s.box)} but cannot reach level ${level}, where ${name(other)} stands.`);
        }
        if (!pick) errors.push(`The spot of ${name(other)} is taken: no step moves ${name(other)} away.`);
        else if (other !== s.box && !waits[s.id].has(pick.id)) errors.push(`${name(s.box)} would arrive before ${name(other)} has left its spot.`);
        if (filled[other] && filled[other] !== s.box) errors.push(`A shelf spot takes one box: ${name(filled[other])} and ${name(s.box)} both go to ${name(other)}’s.`);
        filled[other] = s.box;
      }
    }
  }
  for (const box in holding) errors.push(`${name(box)} is picked up but never put down.`);
  for (const s of plan.steps) for (const a of s.after ?? []) if (!ids.has(a)) errors.push(`“${s.id}” waits for “${a}”, which is not a step.`);
  if (!errors.length) errors.push(...exchangeErrors(plan, world, waits));
  return errors;
}

// Boxes that trade spots are all in the air at once, so they need that many robots at the same time.
function exchangeErrors(plan, world, waits) {
  const groups = circles(plan.steps).filter(circle => {
    const picks = circle.map(b => plan.steps.find(s => s.do === 'PICK' && s.box === b).id);
    const puts = circle.map(b => plan.steps.find(s => s.do === 'PLACE' && s.box === b));
    return puts.every(p => picks.every(id => waits[p.id].has(id))); // each put waits for every pick: truly together
  });
  const list = boxes => boxes.map(world.label).join(' and ');
  for (const circle of groups) {
    const able = new Set(circle.flatMap(world.carriers));
    if (circle.length > able.size) {
      return [`Moving ${list(circle)} round needs ${circle.length} robots holding a box at once; only ${[...able].join(' and ')} can. Put one down at a free place in between.`];
    }
  }
  for (let i = 0; i < groups.length; i++) for (let j = i + 1; j < groups.length; j++) {
    const first = group => plan.steps.filter(s => s.do === 'PICK' && group.includes(s.box)).map(s => s.id);
    const puts = group => plan.steps.filter(s => s.do === 'PLACE' && group.includes(s.box)).map(s => s.id);
    const after = (a, b) => first(b).every(p => puts(a).every(q => waits[p].has(q)));
    if (!after(groups[i], groups[j]) && !after(groups[j], groups[i])) {
      return [`Two exchanges at the same time, ${list(groups[i])} and ${list(groups[j])}: each robot could hold a box of a different one and wait for ever. Do one after the other.`];
    }
  }
  return [];
}
