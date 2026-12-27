// Gazebo on this computer, as the page sees it: the button in the header, the card while it starts, and its panel.
import { gazebo } from '../live.js';
import { clock } from '../timeline.js';
import { h, icon, robotFace, setData, setText } from './dom.js';
import { rows } from './sheet.js';

const STEPS = { code: ['box', 'Get the code'], gazebo: ['cube', 'Open Gazebo'], robots: [null, 'Wake the robots'], planner: ['plan', 'Connect the planner'] };
const PLANNER = { claude: 'Claude plans it, a few cents per mission on your AWS account', rules: 'Without Claude only two kinds of sentence work: “Move A-037 from zone A to the dock” and “Go to zone B”' };
const NAMES = { off: 'Closed', starting: 'Starting', ready: 'Open', stopping: 'Closing', failed: 'Did not start' };

export class GazeboPanel {
  constructor({ button, card, sheet, say, again }) {
    Object.assign(this, { button, card, sheet, say, again, info: null, mission: null });
    this.word = h('span', {}, 'Gazebo');
    button.append(h('i.lamp'), this.word);
    button.onclick = () => this.open();
    this.title = h('h2'); this.time = h('span.time'); this.text = h('p.what', { dir: 'auto' }); this.foot = h('p.quiet');
    this.steps = h('ol', {}, Object.entries(STEPS).map(([id, [ic, name]]) => h('li', { data: { step: id } },
      h('span.disc', {}, ic ? icon(ic, 22) : ['husky1', 'mir1', 'jackal1'].map(r => h('span.face', { data: { robot: r } }, robotFace(r, 30)))), h('span', {}, name))));
    this.actions = h('div.actions');
    card.append(h('header', {}, this.title, this.time), this.text, this.steps, this.foot, this.actions);
  }

  // what the server says about Gazebo, with the mission that waits for it
  tell(info, mission) {
    this.info = info; this.mission = mission;
    this.button.hidden = !info?.can;
    if (!info?.can) { this.card.hidden = true; return; }
    setData(this.button, 'state', info.state);
    this.button.setAttribute('aria-label', `Gazebo: ${NAMES[info.state].toLowerCase()}`);
    const { state } = info, starting = state === 'starting', failed = state === 'failed' && this.card.dataset.closed !== info.error;
    this.card.hidden = !starting && !failed;
    if (this.card.hidden) return;
    if (starting) delete this.card.dataset.closed;
    setData(this.card, 'state', state);
    setText(this.title, starting ? 'Starting Gazebo' : info.step ? 'Gazebo did not start' : 'Gazebo stopped');
    setText(this.time, starting ? clock(info.seconds) : '');
    setText(this.text, failed ? info.error : mission ? `“${mission}”` : '');
    setText(this.foot, failed ? '' : mission ? `The robots begin as soon as they are awake. ${PLANNER[info.planner]}.` : 'This takes about a minute.');
    this.steps.hidden = failed;
    const at = info.steps.indexOf(info.step);
    for (const li of this.steps.children) {
      const i = info.steps.indexOf(li.dataset.step);
      setData(li, 'state', i < at ? 'done' : i > at ? 'next' : 'now');
      for (const f of li.querySelectorAll('.face')) setData(f, 'awake', i < at || info.awake.includes(f.dataset.robot));
    }
    if (this.shown !== state) {
      this.shown = state;
      this.actions.replaceChildren(...(starting ? [h('button.outlined', { type: 'button', onclick: () => this.turn('close') }, 'Cancel')]
        : [h('button.filled', { type: 'button', onclick: () => this.again() }, 'Try again'), h('button.outlined', { type: 'button', onclick: () => { this.card.dataset.closed = this.info.error; this.card.hidden = true; } }, 'Dismiss')]));
    }
  }

  async turn(what) {
    try { this.sheet.close(); await gazebo(what); } catch (e) { this.say(e.message); }
    this.again(what);
  }

  open() {
    const { info } = this, on = info.state === 'ready';
    this.sheet.show('Gazebo', [
      rows([['State', NAMES[info.state] + (on ? ` for ${clock(info.seconds)} min` : '')], ['Planner', info.planner === 'claude' ? 'Claude, on your AWS account' : 'Fixed rules, two kinds of sentence'], ['Window', info.window ? 'Opens on this screen' : 'Hidden']]),
      h('p.lead.apart', {}, on ? 'Every mission you send runs here. Boxes stay where the robots leave them. Close it and open it again to put them all back.'
        : 'Send a mission and Gazebo opens by itself, in about a minute.'),
      h('div.actions', {}, on || info.state === 'starting' ? h('button.outlined', { type: 'button', onclick: () => this.turn('close') }, icon('stop', 14), 'Close Gazebo')
        : h('button.filled', { type: 'button', disabled: info.state === 'stopping', onclick: () => this.turn('open') }, icon('play', 18), 'Open Gazebo')),
    ]);
  }
}
