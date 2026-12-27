// A picture of a recorded run: the warehouse from above with the ways the robots really drove.
import { s } from './dom.js';

export function poster(run, world) {
  const e = s('svg', { class: 'poster', 'aria-hidden': 'true', preserveAspectRatio: 'xMidYMid slice' }), racks = s('g', { class: 'racks' });
  for (const [x, y, yaw, depth, length] of Object.values(world.racks)) racks.append(s('rect', { x: -depth / 2, y: -length / 2, width: depth, height: length, rx: 0.12, transform: `translate(${x} ${-y}) rotate(${-yaw * 180 / Math.PI})` }));
  for (const o of world.obstacles) if (o[0] === 'conveyor' && o[4] > 0.5) racks.append(s('rect', { class: 'dock', x: -o[3] / 2, y: -o[4] / 2, width: o[3], height: o[4], transform: `translate(${o[1]} ${-o[2]}) rotate(${-o[5] * 180 / Math.PI})` }));
  e.append(racks);
  e.setAttribute('viewBox', '-7 -31 22 12');
  fetch(`data/runs/${run.id}.json`).then(r => r.json()).then(full => {
    const all = [];
    for (const id of world.robotIds) {
      const track = full.tracks[id] ?? [], moved = track.some(p => Math.hypot(p[1] - track[0][1], p[2] - track[0][2]) > 1);
      const [hx, hy] = track.length ? track.at(-1).slice(1) : world.robots[id].home;
      if (moved) {
        all.push(...track.map(p => [p[1], -p[2]]));
        const d = track.filter((p, i) => i % 3 === 0 || i === track.length - 1).map((p, i) => `${i ? 'L' : 'M'}${p[1].toFixed(2)} ${(-p[2]).toFixed(2)}`).join('');
        e.append(s('path', { d, class: `way ${id}` }));
      }
      if (moved || !full.tasks.length) e.append(s('circle', { cx: hx, cy: -hy, r: 0.75, class: `end ${id}` }));
      if (!full.tasks.length) all.push([hx, -hy]);
    }
    for (const b of full.blocks) { all.push([b.x, -b.y]); e.append(s('path', { d: `M${b.x - 0.7} ${-b.y - 0.7}l1.4 1.4m0-1.4l-1.4 1.4`, class: 'cross' })); }
    if (!all.length) return;
    // frame the drive in the shape of the card
    const xs = all.map(p => p[0]), ys = all.map(p => p[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const h = Math.max(y1 - y0 + 4, (x1 - x0 + 4) / 2, 9);
    e.setAttribute('viewBox', `${(x0 + x1) / 2 - h} ${(y0 + y1) / 2 - h / 2} ${2 * h} ${h}`);
  }).catch(() => {});
  return e;
}
