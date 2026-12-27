// The chat with Claude about a mission that is not clear yet: a normal chat, on the map. The talk itself is the
// backend's (each question brings all turns so far); here is only what is shown while it is on the way.
import { h, icon } from './dom.js';

// **bold**, *italic*, `code`, lists and paragraphs of a chat reply, as elements: the words never become markup
export function written(text) {
  const words = line => line.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)/).filter(Boolean).map(w =>
    w.startsWith('**') && w.length > 4 ? h('strong', {}, words(w.slice(2, -2))) : /^\*[^*]+\*$/.test(w) ? h('em', {}, w.slice(1, -1)) : /^`[^`]+`$/.test(w) ? h('code', {}, w.slice(1, -1)) : w);
  const out = [];
  let list = null, para = null, quote = null;
  for (const raw of text.split('\n')) {
    const cited = /^\s*>/.test(raw), line = raw.replace(/^\s*>\s?/, '').trim(), item = /^(?:[-*•]|(\d+)[.)])\s+(.*)$/.exec(line);
    if (item) {
      const tag = item[1] ? 'ol' : 'ul';
      if (list?.localName !== tag) out.push(list = h(tag, { dir: 'auto', start: item[1] ?? null }));
      list.append(h('li', { dir: 'auto' }, words(item[2])));
      para = null;
    } else if (!line) para = null; // a list goes on after an empty line
    else {
      list = null;
      if (para && quote === cited) para.append(h('br'), ...words(line)); else out.push(para = h(cited ? 'blockquote' : 'p', { dir: 'auto' }, words(line)));
      quote = cited;
    }
  }
  return out;
}

export class Chat {
  constructor(where) { this.where = where; this.card = null; }

  // q: the open question, null when none waits. send(id, text) gives the person's words to the backend
  ask(q, send) {
    if (!q) { if (this.card && !this.over) this.think(); return; }
    const turns = q.turns?.length ? q.turns : [{ who: 'llm', text: q.question }], key = `${q.id} ${turns.length} ${q.question}`;
    if (this.key === key) return;
    if (this.id !== q.id || !this.card) this.build(q);
    Object.assign(this, { key, id: q.id, send, over: false, waits: false });
    this.log.replaceChildren(...turns.map(t => this.bubble(t.who, t.text)));
    this.ready();
    this.down();
  }

  build(q) {
    this.close();
    this.log = h('div.log', { role: 'log', 'aria-live': 'polite', tabindex: '0' });
    this.input = h('textarea', { dir: 'auto', rows: '1', maxlength: '900', placeholder: 'Reply to Claude', 'aria-label': 'Your message',
      oninput: () => this.ready(),
      onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.say(); } } });
    this.button = h('button.filled', { type: 'submit', 'aria-label': 'Send' }, icon('up', 20));
    this.form = h('form', { onsubmit: e => { e.preventDefault(); this.say(); } }, this.input, this.button);
    this.card = h('section.chat', { 'aria-label': 'Chat with Claude' },
      h('header', {}, h('span.dot'), h('strong', {}, q.robot ? `${q.robot} asks` : 'Claude'), h('button', { type: 'button', 'aria-label': 'Close the chat', hidden: true, onclick: () => this.close() }, icon('close', 18))), this.log, this.form);
    this.where.append(this.card);
    this.input.focus({ preventScroll: true });
  }

  bubble(who, text) { return h(`div.msg.${who === 'person' ? 'me' : 'claude'}`, {}, who === 'person' ? h('p', { dir: 'auto' }, text) : written(text)); }

  // the button works only when there is something to send and Claude is not writing
  ready() {
    this.button.disabled = this.waits || !this.input.value.trim();
    this.input.style.height = 'auto';
    this.input.style.height = `${Math.min(this.input.scrollHeight + 2, 120)}px`;
  }

  async say() {
    const text = this.input.value.trim();
    if (!text || this.waits) return;
    const mine = this.bubble('person', text);
    this.log.querySelector('.problem')?.remove();
    this.log.append(mine);
    this.input.value = '';
    this.think();
    try { await this.send(this.id, text); } catch (e) {
      mine.remove();
      this.input.value = text;
      this.stopThinking();
      this.log.append(h('p.problem', { role: 'alert' }, `Not sent: ${e.message}`));
      this.down();
    }
    this.input.focus({ preventScroll: true });
  }

  think() {
    if (!this.waits) this.log.append(h('div.msg.claude.typing', { role: 'status', 'aria-label': 'Claude is writing' }, h('i'), h('i'), h('i')));
    this.waits = true;
    this.ready();
    this.down();
  }

  stopThinking() { this.log.querySelector('.typing')?.remove(); this.waits = false; this.ready(); }

  // the mission is planned, refused or cancelled: a last word, and the chat can be closed
  end(text) {
    if (!this.card || this.over) return;
    this.over = true;
    this.stopThinking();
    this.log.append(this.bubble('llm', text));
    this.form.hidden = true;
    this.card.querySelector('header button').hidden = false;
    this.down();
  }

  down() { this.log.scrollTop = this.log.scrollHeight; }
  close() { this.card?.remove(); this.card = this.key = this.id = null; this.over = false; this.waits = false; }
}
