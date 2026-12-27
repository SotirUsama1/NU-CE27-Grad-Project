// What happened so far, one line per event. A line can be opened when there is more behind it.
import { h, icon, robotFace } from './dom.js';
import { clock } from '../timeline.js';

const ICONS = { sent: 'note', plan: 'plan', back: 'again', refused: 'close', note: 'ideas', missed: 'alert', pick: 'pick', put: 'place', look: 'look', retry: 'again', block: 'alert', fail: 'alert', ask: 'help', answer: 'person', end: 'check' };

export class Story {
  constructor(host, { onseek, onmore }) {
    Object.assign(this, { host, onseek, onmore });
    this.list = h('ol.events');
    this.box = h('div.scroll', { tabindex: '0', role: 'region', 'aria-label': 'What happened' }, this.list);
    host.append(this.box);
  }

  open(tl, keep = false) {
    this.tl = tl;
    if (!keep) this.n = -1;
    this.list.replaceChildren(...tl.story.map(e => {
      const more = e.detail || e.picture;
      const line = h('li', { data: { type: e.type, robot: e.robot ?? '' }, hidden: true },
        h('button.jump', { type: 'button', title: 'Go to this moment', onclick: () => this.onseek(e.t) }, h('span.at', {}, clock(e.t)), h('span.ic', {}, e.robot && ['pick', 'put', 'look'].includes(e.type) ? robotFace(e.robot, 32) : icon(ICONS[e.type] ?? 'note', 17)),
          h('span.text', {}, e.robot ? h('b', {}, e.robot) : null, e.robot ? ` ${e.text}` : e.text)),
        more ? h('button.more', { type: 'button', onclick: () => this.onmore(e) }, e.picture ? icon('camera', 15) : null, 'Why') : null);
      return line;
    }));
    if (keep) { const n = this.n; this.n = -1; this.draw(this.t ?? 0, n); }
  }

  draw(t) {
    this.t = t;
    const n = this.tl.story.filter(e => e.t <= t).length;
    if (n === this.n) return;
    this.n = n;
    [...this.list.children].forEach((li, i) => { li.hidden = i >= n; li.classList.toggle('latest', i === n - 1); });
    this.box.scrollTop = this.box.scrollHeight;
  }
}
