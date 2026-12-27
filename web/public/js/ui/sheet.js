// One panel for everything that is shown on demand: recorded runs, details of a task, the reason for a decision, help.
import { h, icon } from './dom.js';

export class Sheet {
  constructor() {
    this.title = h('h2', { id: 'sheet-title' });
    this.body = h('div.body');
    this.dialog = h('dialog.sheet', { 'aria-labelledby': 'sheet-title' }, h('header', {}, this.title, h('button.plain', { type: 'button', 'aria-label': 'Close', onclick: () => this.close() }, icon('close'))), this.body);
    this.dialog.addEventListener('click', e => { if (e.target === this.dialog) this.close(); });
    document.body.append(this.dialog);
  }

  show(title, content, { wide = false } = {}) {
    this.title.textContent = title;
    this.body.replaceChildren(...[content].flat().filter(Boolean));
    this.dialog.classList.toggle('wide', wide);
    if (!this.dialog.open) this.dialog.showModal();
    this.body.scrollTop = 0;
  }

  close() { this.dialog.close(); }
}

export const rows = list => h('dl.rows', {}, list.filter(([, v]) => v != null && v !== '').map(([k, v]) => [h('dt', {}, k), h('dd', { dir: 'auto' }, v)]));
