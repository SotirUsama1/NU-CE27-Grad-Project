// Play, pause, speed, and a track per robot that shows when it drove, worked or stood waiting.
import { h, icon, s, setText } from './dom.js';
import { clamp } from '../world.js';
import { clock } from '../timeline.js';

export const SPEEDS = [1, 4, 8, 16];
const MARKS = { ask: 'help', block: 'alert', fail: 'alert', retry: 'again', back: 'again' };

export class Transport {
  constructor(host, world, { onseek, ontoggle, onspeed, onlive }) {
    Object.assign(this, { host, world, onseek });
    this.play = h('button.round', { type: 'button', onclick: ontoggle, 'aria-label': 'Play' }, icon('play'));
    this.time = h('span.time', {}, '0:00'); this.total = h('span.total', {}, '/ 0:00');
    this.speeds = h('div.speeds', { role: 'group', 'aria-label': 'Speed' }, SPEEDS.map(v => h('button', { type: 'button', 'aria-pressed': 'false', onclick: () => onspeed(v), data: { v } }, `${v}×`)));
    this.golive = h('button.outlined.small', { type: 'button', hidden: true, onclick: onlive }, icon('live', 16), 'Now');
    this.rows = h('div.rows');
    this.marks = h('div.marks');
    this.head = h('i.playhead');
    this.slider = h('input', { type: 'range', min: '0', max: '1', step: '0.1', value: '0', 'aria-label': 'Time in the run' });
    this.slider.addEventListener('input', () => onseek(+this.slider.value));
    this.tip = h('div.tip', { hidden: true });
    this.names = h('div.names', { 'aria-hidden': 'true' });
    this.track = h('div.track', {}, this.rows, this.marks, this.head, this.slider, this.tip);
    this.track.addEventListener('pointermove', e => this.hover(e));
    this.track.addEventListener('pointerleave', () => { this.tip.hidden = true; });
    host.append(h('div.buttons', {}, this.play, h('div.clock', {}, this.time, this.total), this.speeds, this.golive), h('div.tracks', {}, this.names, this.track));
  }

  open(tl) {
    this.tl = tl;
    this.used = this.world.robotIds.filter(id => tl.cards.some(c => c.robot === id) || tl.run.out[id] != null);
    if (!this.used.length) this.used = this.world.robotIds;
    this.names.replaceChildren(...this.used.map(id => h('span', { data: { robot: id } }, id)));
    this.slider.max = tl.duration;
    setText(this.total, `/ ${clock(tl.duration)}`);
    this.parts = Object.fromEntries(this.used.map(id => [id, this.segments(id)]));
    this.rows.replaceChildren(...this.used.map(id => {
      const svg = s('svg', { preserveAspectRatio: 'none', viewBox: `0 0 ${tl.duration || 1} 10`, 'data-robot': id });
      for (const p of this.parts[id]) svg.append(s('rect', { x: p.from, width: Math.max(0.1, p.to - p.from), y: p.kind === 'work' ? 0 : p.kind === 'drive' ? 3 : 4.4, height: p.kind === 'work' ? 10 : p.kind === 'drive' ? 4 : 1.2, class: p.kind }));
      return svg;
    }));
    this.marks.replaceChildren(...tl.story.filter(e => MARKS[e.type] && !(e.last) && e.t > 1).map(e => {
      const m = h('span.mark', { data: { type: e.type } }, icon(MARKS[e.type], 14));
      m.style.left = `${e.t / tl.duration * 100}%`;
      return m;
    }));
  }

  segments(id) {
    const out = [], tl = this.tl, end = tl.duration, step = Math.max(1, end / 700);
    const add = (kind, from, to, text) => { if (to > from) out.push({ kind, from, to, text }); };
    for (const c of tl.cards) if (c.robot === id && c.work != null && c.kind !== 'REPORT') add('work', c.work, c.end ?? c.failed ?? end, tl.robotAt(id, c.work + 0.1).text);
    let from = 0, was = null;
    for (let t = 0; t <= end + step; t += step) {
      const r = tl.robotAt(id, Math.min(t, end)), kind = t > end ? null : r.stage === 'work' ? null : r.moving ? 'drive' : 'rest', text = r.text;
      if (kind !== was?.kind || text !== was?.text) { if (was?.kind) add(was.kind, from, Math.min(t, end), was.text); from = t; was = { kind, text }; }
    }
    return out;
  }

  hover(e) {
    const b = this.rows.getBoundingClientRect(), x = clamp((e.clientX - b.left) / b.width, 0, 1), t = x * this.tl.duration;
    const row = Math.floor((e.clientY - b.top) / (b.height / this.used.length)), id = this.used[row];
    this.tip.hidden = !id;
    if (!id) return;
    const seg = this.parts[id].find(p => t >= p.from && t < p.to), dt = seg ? `${clock(seg.from)} to ${clock(seg.to)}` : clock(t);
    this.tip.replaceChildren(h('b', {}, id), ` ${seg?.text ?? ''}`, h('br'), h('span', {}, dt));
    const w = this.tip.offsetWidth, tb = this.track.getBoundingClientRect();
    this.tip.style.transform = `translateX(${clamp(e.clientX - tb.left - w / 2, 0, tb.width - w)}px)`;
  }

  draw(t, { playing, speed, live, behind }) {
    setText(this.time, clock(t));
    this.head.style.left = `${clamp(t / (this.tl.duration || 1), 0, 1) * 100}%`;
    if (document.activeElement !== this.slider || playing) this.slider.value = t;
    this.slider.setAttribute('aria-valuetext', `${clock(t)} of ${clock(this.tl.duration)}`);
    const state = playing ? 'pause' : !live && t >= this.tl.duration ? 'again' : 'play';
    if (this.shown !== state) { this.shown = state; this.play.replaceChildren(icon(state)); this.play.setAttribute('aria-label', { pause: 'Pause', again: 'Play again', play: 'Play' }[state]); }
    for (const b of this.speeds.children) b.setAttribute('aria-pressed', String(+b.dataset.v === speed));
    this.speeds.hidden = !!live;
    this.golive.hidden = !(live && behind);
  }
}
