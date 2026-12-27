import { preview } from '../js/sim/simulate.js';
// drives a mission in the preview and says what is wrong with the trip, if anything
export function tryDrive(text, world) {
  const began = performance.now(), run = preview(text, world), ms = performance.now() - began;
  if (run.refusal) return { text, refused: run.refusal, ms };
  const at = (track, t) => { let i = track.findIndex(p => p[0] > t); if (i < 0) return track.at(-1).slice(1, 3); if (!i) i = 1; const a = track[i - 1], b = track[i], f = (t - a[0]) / (b[0] - a[0] || 1); return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f]; };
  let near = 99, when = 0; const ids = Object.keys(run.tracks);
  for (let t = 0; t < run.duration; t += 0.5) for (let i = 0; i < 3; i++) for (let j = i + 1; j < 3; j++) {
    const a = at(run.tracks[ids[i]], t), b = at(run.tracks[ids[j]], t), d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (d < near) { near = d; when = t; }
  }
  let back = 0; for (const id of ids) run.tracks[id].forEach((p, i, l) => { if (i && p[0] < l[i - 1][0]) back++; });
  const open = run.tasks.filter(t => t.status !== 'COMPLETED').length;
  const early = run.tasks.filter(t => t.deps.some(d => run.tasks.find(x => x.key === d).end > t.start)).length;
  return { text, status: run.status, s: Math.round(run.duration), ms: Math.round(ms), near: +near.toFixed(2), when, back, open, early, robots: [...new Set(run.tasks.map(t => t.robot))].join() };
}
