// The rules planner of the browser preview: a mission sentence in, a compact plan out. No language model: it knows the
// wording in words.js and says so when it does not understand. The live system plans with the LLM instead.

import * as W from './words.js';
import { resolve } from './conditions.js';
import { checkPlan } from './check.js';
import { circles, move, viaStaging } from './steps.js';

const THERE = /\bthere\b|هناك|\bto it\b/;
const BOXES = /\bbox(?:es)?\b|\bparcels?\b|\bitems?\b|صناديق|صندوق|\beverything\b|\ball\b|كل|اللي/;
const refuse = reason => ({ refused: reason });

// ---- which boxes and places the text names

function pool(text, world) {
  const racks = [...text.matchAll(W.RACK)].map(m => `rack_${m[1]}_${m[2]}`);
  const levels = [...text.matchAll(W.LEVEL)].map(W.levelOf);
  const zones = [...text.matchAll(W.ZONE)].filter(m => isSource(text, m.index)).map(m => m[1]);
  const everywhere = /warehouse|المخزن/.test(text);
  if (!racks.length && !zones.length && !everywhere) return null;
  const unknown = racks.find(r => !(r in world.racks));
  if (unknown) return { unknown: `There is no ${world.rackName(unknown)}.` };
  const all = Object.keys(world.boxes).filter(id => {
    const b = world.boxes[id];
    if (racks.length && !racks.includes(b.rack)) return false;
    if (zones.length && !zones.includes(id[4])) return false;
    return !levels.length || levels.includes(b.level);
  });
  const from = racks.length ? racks.map(world.rackName).join(', ') : zones.length ? zones.map(z => `zone ${z.toUpperCase()}`).join(', ') : 'the warehouse';
  return { all, able: all.filter(b => world.carriers(b).length), from: levels.length ? `${from}, level ${levels.join(', ')}` : from };
}

function isSource(text, at) {
  const before = text.slice(Math.max(0, at - 14), at);
  if (/(?:\bfrom|من)\s*(?:the\s+)?$/.test(before)) return true;
  return /(?:\bin|\binside|\bof|في)\s*(?:the\s+)?$/.test(before) && BOXES.test(text.slice(0, at)) && !/(?:middle|cent(?:re|er)) of\s*$/.test(before)
    && !W.labels(text.slice(0, at)).length;
}

function targets(text) {
  const spots = [];
  for (const m of text.matchAll(new RegExp(`${W.SLOT.source}`, 'g'))) {
    const box = W.labels(text).find(l => l.at >= m.index + m[0].length - 1 && l.at <= m.index + m[0].length + 4);
    if (box) spots.push({ at: m.index, id: `slot:${box.id}`, label: box.at });
  }
  const places = W.destinations(text).filter(d => !(d.zone && isSource(text, d.at)));
  return { spots, all: [...spots, ...places].sort((a, b) => a.at - b.at) };
}

function placeFor(at, sentence, all, start) {
  const here = all.filter(d => d.at >= start && d.at < start + sentence.length);
  const after = here.filter(d => d.at > at), before = here.filter(d => d.at < at);
  if (after.length || before.length) return (after[0] ?? before.at(-1)).id;
  const ids = [...new Set(all.map(d => d.id))];
  return ids.length === 1 ? ids[0] : all.filter(d => d.at < at).at(-1)?.id ?? null;
}

// ---- the parts of a mission

function takeExceptions(text, world) {
  const out = new Set(), at = text.search(W.EXCEPT);
  if (at < 0) return { text, out };
  const tail = text.slice(at), end = tail.slice(4).search(/[.;؛]/), part = end < 0 ? tail : tail.slice(0, end + 4);
  W.labels(part).forEach(l => out.add(l.id));
  const zones = [...part.matchAll(W.ZONE)].map(m => m[1]), levels = [...part.matchAll(W.LEVEL)].map(W.levelOf);
  const racks = [...part.matchAll(W.RACK)].map(m => `rack_${m[1]}_${m[2]}`);
  for (const id in world.boxes) {
    const b = world.boxes[id];
    if (zones.includes(id[4]) || levels.includes(b.level) || racks.includes(b.rack)) out.add(id);
  }
  return { text: `${text.slice(0, at)}${end < 0 ? '' : tail.slice(end + 4)}`, out };
}

function takeSwaps(text) {
  const pairs = [];
  let on = false, tag = null;
  const kept = text.replace(/[^,،.;؛]+/g, clause => {
    const found = W.labels(clause);
    const swaps = W.SWAP.test(clause);
    on = found.length === 2 && (swaps || (on && !W.CARRY.test(clause) && !W.destinations(clause).length && !/مكان|place|spot/.test(clause)));
    if (swaps && found.length === 1) tag = found[0].id;
    if (!on) return clause;
    pairs.push([found[0].id, found[1].id]);
    return ' '.repeat(clause.length);
  });
  return { text: kept, pairs, lone: pairs.length ? null : tag };
}

// "take the box, then inspect" and "after the box is there, inspect": the look comes after the boxes
function checksLast(text) {
  const look = [...text.matchAll(W.INSPECT)][0]?.index ?? -1, boxes = W.labels(text).map(l => l.at).filter(at => at >= 0);
  if (look < 0 || !boxes.length || Math.min(...boxes) > look) return false;
  const between = text.slice(Math.min(...boxes), look);
  if (/(?:\bfirst\b|\bbefore\b|\bafter\b|\bonce\b|\bwait\w*\b|\buntil\b|\bbut\b|قبل|بعد ما|الاول)[^,،.]*$/.test(between) && !/\bafter that\b/.test(between)) return false;
  if (/\bfirst\b|الاول/.test(text.slice(look))) return false;
  return W.THEN.test(between) || /\bfinally\b|\blastly\b|في الاخر/.test(between) || /^\s*(?:\bafter\b|\bonce\b|\bwhen\b|بعد ما|لما)/.test(text);
}

function takeChecks(text, all) {
  const checks = [];
  let kept = text, back = false;
  for (const m of text.matchAll(W.INSPECT)) {
    const tail = text.slice(m.index), end = tail.search(/[,،.;؛]|\bbefore\b|\bthen\b|\band (?:then )?(?:take|bring|carry|move|deliver|put|send|swap|exchange|switch|trade)|قبل|وبعد| و(?:بدل|ودي|انقل|هات|خد)/);
    const part = end < 0 ? tail : tail.slice(0, end);
    const boxes = W.labels(part).map(l => l.id), places = W.destinations(part).map(d => d.id);
    const before = all.filter(d => d.at < m.index).at(-1)?.id;
    // "take it to zone B and inspect it": a look at what was just brought
    if (!boxes.length && !places.length && before && W.labels(text.slice(0, m.index)).length) back = true;
    for (const at of boxes.length ? boxes.slice(0, 1) : places.length ? places : [before]) if (at && !checks.includes(at)) checks.push(at);
    if (places.length || boxes.length) kept = kept.slice(0, m.index) + ' '.repeat(part.length) + kept.slice(m.index + part.length);
  }
  return { checks, text: kept, back };
}

// "don't take A-037 to the dock": not a job. "Don't touch it until ..." is one, and is read as an order in time
function forbids(text) {
  const m = text.match(/(?:\bdon'?t|\bdo not|\bnever)\s+(?:take|move|bring|carry|deliver|put|send|swap)\b[^.,;]*|(?:متوديش|ماتوديش|متنقلش|ماتنقلش|متبدلش|ماتبدلش)[^.,،]*/);
  return m && W.labels(m[0]).length && !/until|before|unless|غير لما|قبل|الا لما/.test(m[0]) ? m[0].trim() : null;
}

// pieces of the mission in which nothing was recognised, so the page can say it left them out
const KNOWN = /\d|\b(?:box(?:es)?|racks?|shel(?:f|ves)|levels?|zones?|dock|staging|home|truck|conveyor|swap|order|first|last|same time|once|parallel|robots?|way|path|route|block(?:ed)?|closed|empty|full|busy|spots?|places?|there|it|them|both|either|any|all|each|rest|others?|please|thanks|stays?|leave|wait|finish(?:ed)?|done|ready|after that)\b/i;
export const unread = raw => raw.split(/[,.;:]|\band\b|\bthen\b|\bbut\b/i).map(c => c.trim()).filter(c => /^[\x20-\x7e]+$/.test(c) && c.split(/\s+/).length > 1 && !KNOWN.test(c) && !new RegExp(W.INSPECT.source, 'i').test(c));

function readOrder(text, orders) {
  const only = [...new Set(orders.map(o => o.box))], first = new Set(), pickAfter = [], putAfter = [];
  const L = '([a-d])[-_ ]?(\\d{3})';
  const gap = n => `(?:(?![a-d][-_ ]?\\d{3})[^.,،]){0,${n}}?`; // words between, but no other box
  const id = (a, b) => `box_${a}_${b}`;
  for (const m of text.matchAll(new RegExp(`(?:don'?t|do not|nobody|no one|ماحدش|محدش|ماتلمسش)[^.]{0,24}?${L}${gap(8)}(?:until|before|غير لما|قبل ما|الا لما)[^.]{0,12}?${L}`, 'g'))) pickAfter.push([id(m[1], m[2]), id(m[3], m[4])]);
  for (const m of text.matchAll(new RegExp(`${L}${gap(28)}(?:\\bfirst\\b|الاول)`, 'g'))) if (!/الدور\s*(?:ال)?$/.test(m[0].slice(0, -5))) first.add(id(m[1], m[2]));
  for (const m of text.matchAll(new RegExp(`(?:\\bfirst\\b|start with|ابدا ب)${gap(10)}${L}`, 'g'))) first.add(id(m[1], m[2]));
  for (const m of text.matchAll(new RegExp(`${L}[^.]{0,24}?(?:\\bbefore\\b|قبل)(?! ما)\\s*(?:box\\s*)?${L}`, 'g'))) putAfter.push([id(m[3], m[4]), id(m[1], m[2])]);
  for (const m of text.matchAll(new RegExp(`${L}[^.,]{0,24}?(?:\\bafter\\b)\\s*(?:box\\s*)?${L}`, 'g'))) putAfter.push([id(m[1], m[2]), id(m[3], m[4])]);
  const starts = [...first].filter(b => only.includes(b));
  if (starts.length !== 1 || pickAfter.length) starts.length = 0;
  const lead = starts[0];
  const chained = W.IN_ORDER.test(text) || (W.THEN.test(text) && !W.ANY_ORDER.test(text));
  const rank = {};
  if (chained) {
    const then = [...text.matchAll(new RegExp(W.THEN.source, 'g'))].map(m => m.index), byIndex = !then.length;
    orders.forEach((o, i) => { rank[o.box] ??= byIndex ? i : then.filter(x => x < o.at).length; });
  }
  for (const box of only) {
    if (lead && box !== lead) putAfter.push([box, lead]);
    if (!chained || box === lead) continue;
    const lower = only.filter(b => b !== lead && rank[b] < rank[box]).map(b => rank[b]);
    if (lower.length) only.filter(b => b !== lead && rank[b] === Math.max(...lower)).forEach(b => putAfter.push([box, b]));
  }
  return { pickAfter, putAfter };
}

// ---- a mission, read

export function read(mission, world) {
  const raw = W.normal(mission);
  if (!raw) return refuse('Write what should be moved, and where to.');
  const told = resolve(raw, world);
  if (told.refused) return refuse(told.refused);
  const notes = told.notes;
  const fixes = told.text.search(W.CORRECTION);
  let text = told.text;

  const known = [...W.labels(text), ...text.matchAll(W.RACK), ...W.destinations(text)].length;
  if (!known && !BOXES.test(text)) return refuse('This is not a warehouse job. Tell me which box to move and where to.');
  const missing = W.labels(raw).map(l => l.id).find(id => !world.isBox(id));
  if (missing) return refuse(`There is no box ${missing.slice(4).toUpperCase().replace('_', '-')} in this warehouse.`);

  const never = forbids(text);
  if (never) return refuse(`The mission says not to do this: “${never}”. Tell me which box to move and where to.`);
  const { checks, text: rest, back } = takeChecks(text, targets(text).all);
  const swapped = takeSwaps(rest);
  if (swapped.lone) return refuse(`Swap ${world.label(swapped.lone)} with which box?`);
  const cleared = takeExceptions(swapped.text, world);
  text = cleared.text;
  const { spots, all } = targets(text);
  if (!all.length && checks.length && THERE.test(text)) all.push({ at: 0, id: checks[0] });

  if (W.KEEP_EMPTY.test(raw)) {
    const zone = all.find(d => d.zone);
    if (zone) return refuse(`These two contradict each other: boxes go to ${world.placeName(zone.id)}, and ${world.placeName(zone.id)} has to stay empty.`);
  }
  if (W.LEAVE.test(text) && all.length && !told.notes.length && raw === told.text) {
    return refuse('These two contradict each other: move the box, and leave it where it is.');
  }

  // named boxes, then "3 boxes from ...", "all of ..."
  const orders = [], rejected = [];
  const spotLabels = new Set(spots.map(s => s.label));
  let named = W.labels(text).filter(l => !spotLabels.has(l.at) && !cleared.out.has(l.id));
  if (named.length > 1 && W.EITHER.test(text.slice(named[0].end, named.at(-1).at))) {
    const pick = named.find(l => world.carriers(l.id).length);
    if (!pick) return refuse(`Neither can be moved: ${named.map(l => world.whyNot(l.id)).join('; ')}.`);
    notes.push({ kind: 'chose', box: pick.id });
    named = [pick];
  }
  const sentences = [];
  for (const m of text.matchAll(/[^.;؛]+/g)) sentences.push({ start: m.index, text: m[0] });
  const lost = [];
  for (const l of named) {
    const s = sentences.find(x => l.at >= x.start && l.at < x.start + x.text.length);
    const at = placeFor(l.at, s.text, all, s.start);
    if (orders.some(o => o.box === l.id)) continue;
    if (!at) lost.push(l.id); else orders.push({ box: l.id, at, pos: l.at });
  }
  if (lost.length && !orders.length && !swapped.pairs.length && !checks.includes(lost[0])) {
    return refuse(`Where should ${lost.map(world.label).join(' and ')} go? I know the dock, staging, home, zones A to D, and the spot of any box.`);
  }
  if (!named.length && !swapped.pairs.length) {
    const set = pool(text, world);
    if (set?.unknown) return refuse(set.unknown);
    if (set && BOXES.test(text) || set && W.ALL.test(text) || set && /rack/.test(text)) {
      if (!all.length) return refuse(`Where should the boxes from ${set.from} go?`);
      const able = set.able.filter(b => !cleared.out.has(b));
      const counts = W.amounts(text), share = counts.filter(c => all.some(d => d.at > c.at));
      const several = all.length > 1 && share.length >= all.length;
      const parts = several ? all.map((d, i) => ({ at: d.id, n: share.slice(-all.length)[i].n })) : null;
      const wanted = parts ? parts.reduce((n, p) => n + p.n, 0) : counts[0]?.n;
      if (!wanted && W.VAGUE.test(text)) return refuse(`How many boxes? “Some” is not enough to plan with. ${able.length} can be moved from ${set.from}.`);
      if (!able.length) return refuse(`No box on ${set.from} can be moved.`);
      if (wanted > able.length) return refuse(`The mission asks for ${wanted} boxes, but only ${able.length} can be moved from ${set.from}.`);
      const chosen = able.slice(0, wanted ?? able.length);
      if (parts) { let k = 0; for (const p of parts) for (let i = 0; i < p.n; i++) orders.push({ box: chosen[k++], at: p.at, pos: k }); }
      else chosen.forEach((box, i) => orders.push({ box, at: all.at(-1).id, pos: i }));
      if (wanted && wanted < able.length) notes.push({ kind: 'picked', n: wanted, of: able.length, from: set.from });
    } else if (!checks.length) {
      return refuse(all.length ? 'Which box? Name it by its label, for example A-037, or name a rack and level.' : 'Which box, and where to? For example: take A-037 to the dock.');
    }
  }

  for (const [a, b] of swapped.pairs) for (const box of [a, b]) {
    if (!world.carriers(box).length) return refuse(`The swap is not possible: ${world.whyNot(box)}.`);
  }
  for (const o of [...orders]) if (!world.carriers(o.box).length) {
    rejected.push({ item: o.box, reason: world.whyNot(o.box) });
    orders.splice(orders.indexOf(o), 1);
  }
  if (!orders.length && !swapped.pairs.length && !checks.length) {
    return refuse(rejected.length ? `Nothing can be moved: ${rejected.map(x => x.reason).join('; ')}.` : 'I found nothing to move in this mission.');
  }
  const held = new Set([...orders.map(o => o.box), ...swapped.pairs.flat()]);
  const twice = orders.find((o, i) => o.at.startsWith('slot:') && orders.findIndex(p => p.at === o.at) !== i);
  if (twice) return refuse(`A shelf spot takes one box, and two are meant for ${world.placeName(twice.at)}.`);
  for (const o of orders) if (o.at.startsWith('slot:') && !held.has(o.at.slice(5))) {
    return refuse(`The spot of ${world.label(o.at.slice(5))} is not free: ${world.label(o.at.slice(5))} is still on it.`);
  }

  const order = readOrder(fixes > 0 ? told.text.slice(0, fixes).replace(W.IN_ORDER, m => m) + told.text.slice(fixes) : told.text, orders.map(o => ({ ...o, at: o.pos })));
  const now = /\b(?:collect|pick)\w*\s+(?:it\s+)?(?:up\s+)?(?:now|right away|immediately|meanwhile)/.test(raw);
  const gated = checks.length && /\bbefore\b|\bwait|\bfirst\b|\bthen\b|\bafter\b|\bonce\b|قبل|بعد|الاول/.test(raw);
  const last = checks.length > 0 && (back || checksLast(raw));
  return { pairs: swapped.pairs, orders, checks, gated: gated && !last, last, gateOn: now ? 'put' : 'pick', order, rejected, notes };
}

// ---- from what was read to plan steps

function steps(job, world, { serial = false, relay = false } = {}) {
  const out = job.checks.map((at, i) => ({ id: `check_${i + 1}`, do: 'INSPECT', at, after: [] }));
  const gate = job.gated ? out.map(s => s.id) : [];
  const goals = [...job.pairs.flatMap(([a, b]) => [{ box: a, at: `slot:${b}` }, { box: b, at: `slot:${a}` }]), ...job.orders];
  const first = goals.filter((g, i) => goals.findIndex(x => x.box === g.box) === i);
  const second = goals.filter(g => !first.includes(g));
  const rings = circles(first.map(g => ({ do: 'PLACE', ...g })));
  let before = [...gate];
  for (const ring of rings) {
    let made;
    if (relay && ring.length > new Set(ring.flatMap(world.carriers)).size) made = viaStaging(ring, before);
    else {
      const picks = ring.map(b => move(b, '', {})[0].id);
      made = ring.flatMap(b => move(b, first.find(g => g.box === b).at, { pickAfter: [...before], putAfter: picks.filter(p => p !== move(b, '')[0].id) }));
      made = [...made.filter(s => s.do === 'PICK'), ...made.filter(s => s.do === 'PLACE')];
    }
    out.push(...made);
    if (serial) before = made.filter(s => s.do === 'PLACE').map(s => s.id);
  }
  const inRing = new Set(rings.flat());
  const ids = box => [move(box, '')[0].id, move(box, '')[1].id];
  for (const g of first.filter(x => !inRing.has(x.box))) {
    const pickAfter = job.gateOn === 'pick' ? [...gate] : [], putAfter = job.gateOn === 'put' ? [...gate] : [];
    if (g.at.startsWith('slot:')) putAfter.push(ids(g.at.slice(5))[0]);
    for (const [b, a] of job.order.pickAfter) if (b === g.box) pickAfter.push(ids(a)[1]);
    for (const [b, a] of job.order.putAfter) if (b === g.box) putAfter.push(ids(a)[1]);
    out.push(...move(g.box, g.at, { pickAfter: [...new Set(pickAfter)], putAfter: [...new Set(putAfter)] }));
  }
  for (const g of second) out.push(...move(g.box, g.at, { pickAfter: [ids(g.box)[1]], tag: '_2' }));
  if (job.last) {
    const downs = out.filter(s => s.do === 'PLACE').map(s => s.id), looks = out.splice(0, job.checks.length);
    out.push(...looks.map(s => ({ ...s, after: downs })));
  }
  return out;
}

const summary = (job, world) => {
  const parts = job.pairs.map(([a, b]) => `swap ${world.label(a)} and ${world.label(b)}`);
  const by = {};
  for (const o of job.orders) (by[o.at] ??= []).push(world.label(o.box));
  for (const at in by) parts.push(`${by[at].join(', ')} to ${world.placeName(at)}`);
  for (const at of job.checks) parts.unshift(`check ${world.placeName(at)}`);
  const text = parts.join('; ');
  return text[0].toUpperCase() + text.slice(1);
};

// The first plan does everything at once; when the check refuses it, the second does what the check asks for.
export function planMission(mission, world) {
  const job = read(mission, world);
  if (job.refused) return { attempts: [{ ok: false, errors: [job.refused], refused: job.refused, summary: '', steps: [] }], refused: job.refused, notes: [], rejected: [] };
  for (const part of unread(mission)) job.notes.push({ kind: 'unread', text: part });
  const attempts = [];
  for (const options of [{}, { relay: true, serial: true }]) {
    const plan = { steps: steps(job, world, options), summary: summary(job, world) };
    const errors = checkPlan(plan, world);
    attempts.push({ ...plan, ok: !errors.length, errors, refused: null });
    // known limit of the arms (hard-40, H03): a box lifted off the floor cannot go back onto a shelf in Gazebo
    if (!errors.length && plan.steps.some(s => s.id.endsWith('_aside'))) job.notes.push({ kind: 'floor' });
    if (!errors.length) return { attempts, notes: job.notes, rejected: job.rejected, refused: null, plan };
  }
  const refused = attempts.at(-1).errors[0];
  return { attempts, refused, notes: job.notes, rejected: job.rejected };
}
