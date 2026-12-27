// The wide shot above the story: the robot that is busy now, or the whole team before and after the work.
import { h, setText } from './dom.js';

export class Cinema {
  constructor(host, shot, { calm }) {
    Object.assign(this, { host, shot, calm });
    this.name = h('b'); this.text = h('span');
    host.append(shot.renderer.domElement, this.says = h('p.now', {}, this.name, this.text));
  }

  draw(timeline, t, now) {
    const w = this.host.clientWidth, tall = this.host.clientHeight;
    if (!w || !tall || !timeline) return;
    if (!this.calm && now - (this.drew ?? 0) < 0.048) return;
    const robots = timeline.at(t).robots, over = t >= timeline.finish, busy = r => ['ask', 'stuck', 'work', 'drive'].indexOf(r.mood);
    if (this.run !== timeline.run.id) { this.run = timeline.run.id; this.id = null; }
    const now0 = robots.find(r => r.id === this.id), active = robots.filter(r => busy(r) >= 0).sort((a, b) => busy(a) - busy(b));
    // stay with one robot while it is busy, so the picture does not jump
    if (!now0 || busy(now0) < 0 && active.length || active[0] && busy(active[0]) < 2 && busy(now0) > 1) this.id = active[0]?.id ?? null;
    const lead = !over && robots.find(r => r.id === this.id), glad = over ? { COMPLETED: true, REJECTED: false, ESCALATED: false, FAILED: false }[timeline.run.status] : undefined;
    const view = { w, h: tall, mode: lead ? 'run' : 'team', lead, rolled: lead ? timeline.metres(lead.id, t) : 0, glad }, key = [view.mode, lead?.id, lead?.mood, !!lead?.holding, glad, w, tall].join();
    this.says.hidden = !lead;
    if (lead) { this.says.dataset.robot = lead.id; setText(this.name, lead.id); setText(this.text, lead.text); }
    if (this.calm && key === this.key && !this.shot.fresh) return;
    this.key = key; this.drew = now;
    this.shot.draw(view, now);
  }
}
