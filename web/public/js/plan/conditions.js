// "if ... , otherwise ..." in a mission, answered with what is known before the robots start: which boxes can be
// carried, which shelf spots are taken, and (in a preview) that every place is open.

import * as W from './words.js';

const CLOSED = /\bclosed\b|\bblocked\b|\bshut\b|مقفول|اتقفل|مسدود/;
const OPEN = /\bopen\b|مفتوح/;
const TAKEN = /\bnot (?:free|empty)\b|\boccupied\b|\btaken\b|\bfull\b|مش فاضي|مشغول|مليان/;
const FREE = /\bfree\b|\bempty\b|فاضي/;
const CANNOT = /\bcan'?t\b|\bcannot\b|\bcan not\b|\bnot possible\b|\bis fixed\b|ماينفعش|مينفعش|ما ينفعش/;
const CAN = /\bcan be\b|\bis possible\b|ينفع/;

function split(block) {
  const comma = block.search(/[,،:]|\bthen\b/);
  const act = Math.min(...[W.CARRY, W.LEAVE].map(p => { const m = block.slice(3).search(p); return m < 0 ? Infinity : m + 3; }));
  const cut = comma > 0 && W.CARRY.test(block.slice(comma)) | W.LEAVE.test(block.slice(comma)) ? comma : act;
  return Number.isFinite(cut) ? [block.slice(0, cut), block.slice(cut).replace(/^[,،:\s]+/, '')] : [block, ''];
}

function answer(cond, subject, world) {
  const box = W.labels(cond)[0]?.id ?? subject;
  const place = W.destinations(cond)[0]?.id;
  if (CLOSED.test(cond)) return { holds: false, about: 'closed', place };
  if (OPEN.test(cond)) return { holds: true, about: 'open', place };
  if (TAKEN.test(cond) && box) return { holds: true, about: 'taken', box };
  if (FREE.test(cond) && box) return { holds: false, about: 'free', box };
  if (CANNOT.test(cond) && box) return { holds: !world.carriers(box).length, about: 'cannot', box };
  if (CAN.test(cond) && box) return { holds: world.carriers(box).length > 0, about: 'can', box };
  return { holds: false, about: 'unknown', cond: cond.trim() };
}

// { text, notes, refused }: the part of the mission that applies
export function resolve(text, world) {
  const marks = [...text.matchAll(W.IF)].map(m => m.index);
  if (!marks.length) return { text, notes: [] };
  const main = text.slice(0, marks[0]).trim();
  let rest = text.slice(marks[0]), other = '';
  const cut = rest.search(W.ELSE);
  if (cut > 0) { other = rest.slice(cut).replace(W.ELSE, ' ').trim(); rest = rest.slice(0, cut); }
  const blocks = marks.map((at, i) => text.slice(at, Math.min(marks[i + 1] ?? Infinity, cut > 0 ? marks[0] + cut : Infinity))).filter(b => b.trim());

  const notes = [], mainBox = W.labels(main)[0]?.id, mainPlace = W.destinations(main)[0];
  let subject = mainBox, chosen = null, why = null;
  for (const block of blocks) {
    const [cond, action] = split(block);
    const told = answer(cond, subject, world);
    subject = W.labels(block)[0]?.id ?? subject;
    if (told.about === 'unknown') return { refused: `I can’t check “${told.cond}” before the robots start. The live planner may be able to.` };
    if (told.holds && !chosen) { chosen = action; why = told; continue; }
    if (told.about === 'closed' && action && !W.LEAVE.test(action)) {
      const to = W.destinations(action)[0]?.id;
      if (to) notes.push({ kind: 'fallback', from: told.place ?? mainPlace?.id, to });
    }
    why ??= told;
  }
  if (chosen === null) chosen = other || main;
  if (!chosen || (W.LEAVE.test(chosen) && !W.destinations(chosen).length)) {
    const box = why?.box;
    const reason = why?.about === 'taken' || why?.about === 'free'
      ? `The spot of ${world.label(box)} is not free: ${world.label(box)} is on it. The mission says to leave everything where it is.`
      : 'The mission says to leave everything where it is, so there is nothing to do.';
    return { refused: reason };
  }
  if (why?.about === 'cannot' && why.holds) notes.push({ kind: 'instead', box: why.box });
  // an action that says "it" or "there" takes the box and the place from the part before it
  if (!W.labels(chosen).length && subject) chosen = `${chosen} ${world.label(subject).toLowerCase()}`;
  if (!W.destinations(chosen).length && !chosen.match(W.SLOT)) {
    const only = [...new Set(W.destinations(text).map(d => d.id))];
    const to = mainPlace?.id ?? (only.length === 1 ? only[0] : null);
    if (to) chosen = `${chosen} to ${to.replace('_', ' ')}`;
  }
  return { text: chosen, notes };
}
