// A mission running on the project's backend, asked about once a second and written down as a run,
// so the map and the flowchart show it the same way as a recording.

const ASK_MS = 1000, OVER = ['COMPLETED', 'COMPLETED_PARTIAL', 'REJECTED', 'ESCALATED', 'CANCELED', 'FAILED', 'TIMED_OUT'];

async function api(path, body) {
  let r;
  try { r = await fetch(`api/${path}`, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); }
  catch { throw new Error('The page’s own server does not answer. Is server.py running?'); }
  const value = await r.json().catch(() => null);
  if (!r.ok) throw new Error(value?.error ?? `Something went wrong (${r.status}).`);
  return value;
}

// is there a backend to send missions to? Asked now and then; tell(info) on every answer
export function connect(tell) {
  const ask = async () => {
    let info = { on: false }, server = true;
    try { info = await api('info'); } catch (e) { server = !/404|501|server\.py/.test(e.message); }
    tell(info);
    clearTimeout(timer);
    const busy = ['starting', 'stopping'].includes(info.gazebo?.state);
    if (server) timer = setTimeout(ask, busy ? 1000 : info.on ? 5000 : 6000);
  };
  let timer;
  ask();
  return ask;
}

export const gazebo = what => api('gazebo', { text: what });

const boxOf = params => params?.item ?? params?.box_id ?? params?.box ?? null;

export class Live {
  static async send(text, world, on) {
    const sent = await api('missions', { text });
    return new Live(sent.mission_id ?? sent.id ?? sent.mission?.id, text, world, on);
  }

  constructor(id, text, world, { onrun, onquestion }) {
    Object.assign(this, { id, world, onrun, onquestion, follow: true, over: false, t0: Date.now() / 1000, seen: {}, questions: {} });
    this.run = {
      id: `live-${id}`, source: 'live', title: 'Live', text, model: null, status: 'SUBMITTED', duration: 1, refusal: null,
      attempts: [{ start: 0.2, end: Infinity, ok: false, errors: [], summary: '', steps: [], refused: null }],
      tasks: [], decisions: [], answers: [], blocks: [], out: {}, tracks: {},
    };
    onrun(this.run, true);
    this.ask();
  }

  stop() { this.stopped = true; clearTimeout(this.timer); this.onquestion(null, true); }

  async ask() {
    try {
      const news = await api(`missions/${this.id}`);
      if (this.stopped) return;
      this.missed = 0;
      this.take(news);
    } catch (e) { this.missed = (this.missed ?? 0) + 1; if (this.missed === 3) this.note(`No news from the robots’ system: ${e.message}`); }
    if (!this.stopped && !this.over) this.timer = setTimeout(() => this.ask(), ASK_MS);
  }

  // Gazebo was closed under a mission that was still going
  lost() {
    if (this.over) return;
    this.stop();
    Object.assign(this.run, { status: 'CUT', duration: this.now });
    this.over = true;
    this.onrun(this.run);
  }

  get now() { return Date.now() / 1000 - this.t0; }
  note(reason) { this.run.decisions.push({ kind: 'NOTE', reason, plain: reason, t: this.now }); this.onrun(this.run); }

  take({ mission, robots, questions, detail }) {
    const t = this.now, { run } = this, was = run.status;
    run.status = mission.status;
    // database times are on the server's clock; bring them to ours
    const shift = detail ? detail.now - Date.now() / 1000 : 0, time = v => (v == null ? null : Math.max(0, v - shift - this.t0));

    for (const r of robots) if (r.x != null && this.world.robotIds.includes(r.id)) {
      const track = run.tracks[r.id] ??= [[0, r.x, r.y, r.yaw ?? 0]];
      track.push([t, r.x, r.y, r.yaw ?? track.at(-1)[3]]);
      if (['UNRESPONSIVE', 'QUARANTINED', 'MAINTENANCE'].includes(r.status)) run.out[r.id] ??= t; else delete run.out[r.id];
    }

    run.before ??= detail?.before?.map(b => ({ type: b.type, node: b.node, robot: b.robot, box: boxOf(b.params) ?? (b.type === 'WAIT_FOR_LOAD' ? b.node : null) }));
    const tasks = detail?.tasks?.length ? detail.tasks : mission.tasks ?? [], plan = detail?.plan, first = run.attempts[0];
    if (first.end === Infinity && (tasks.length || OVER.includes(mission.status))) {
      const errors = plan?.validation_errors ?? []; // one is the reason in words; more are the rule check's notes to the planner
      const why = plan?.infeasible_reason ?? (errors.length === 1 ? errors[0] : (plan?.rejected ?? []).map(x => x.reason).filter(Boolean).join(' '));
      Object.assign(first, { end: t, ok: tasks.length > 0, summary: plan?.mission_summary ?? plan?.summary ?? '', refused: tasks.length ? null : why || 'The mission was refused.' });
      run.refusal = first.refused;
      if (tasks.length) run.rejected = (plan?.rejected ?? []).map(x => ({ item: x.item ?? x.box ?? '', reason: x.reason ?? '' }));
    }
    const planned = first.ok ? first.end : null, known = Object.keys(this.seen).length > 0;
    let fresh = null;
    run.tasks = tasks.map((x, i) => {
      const key = x.step_key ?? x.id, before = this.seen[x.id], see = this.seen[x.id] ??= { made: known ? t : planned ?? t };
      if (known && !before) fresh ??= key;
      if (x.status === 'CLAIMED') see.start ??= time(x.claimed) ?? t;
      if (['COMPLETED', 'FAILED', 'CANCELED'].includes(x.status)) see.end ??= time(x.completed) ?? t; else delete see.end;
      // back from FAILED: the supervisor let the robot try again (back from CLAIMED: it only gave the task back, the way was taken)
      if (before && see.status === 'FAILED' && ['PENDING', 'CLAIMED'].includes(x.status)) run.decisions.push({ kind: 'RETRY', reason: 'This step is tried again.', t, robot: see.robot, step: key });
      if (x.status === 'FAILED' && see.status !== 'FAILED') see.failedAt = t;
      if (!['FAILED', 'CANCELED'].includes(x.status)) delete see.failedAt;
      Object.assign(see, { status: x.status, robot: x.assigned_robot_id ?? see.robot ?? this.guess(x, robots) });
      const params = x.params ?? {}, last = tasks[i - 1];
      return {
        key, type: x.primitive_type, node: x.target_node, item: boxOf(params),
        deps: x.step_key ? x.depends_on ?? [] : last ? [last.step_key ?? last.id] : [], robot: see.robot ?? null, status: x.status, group: x.affinity_group ?? null,
        start: see.start ?? null, end: x.status === 'COMPLETED' ? see.end : null, made: see.made, added: see.made > (planned ?? 0) + 1, failedAt: see.failedAt ?? (x.status === 'CANCELED' ? see.end : undefined),
      };
    });
    if (fresh) run.decisions.push({ kind: 'PATCH_DAG', reason: 'The supervisor changed the plan.', t, step: null });
    if (mission.status === 'ESCALATED' && was !== 'ESCALATED') run.decisions.push({ kind: 'ESCALATE', reason: 'The robots could not go on alone.', t });

    // one question can take several turns: it keeps its id and gets a new text. No robot: the mission's text is not clear
    for (const q of questions) {
      const key = `${q.turns?.length ?? 0} ${q.question}`; // the same words may come twice in one talk
      if (this.questions[q.id] === key) continue;
      if (this.questions[q.id] && run.answers.at(-1)?.kind === 'QUESTION') run.answers.push({ t, kind: 'ANSWER', text: this.said ?? 'answered elsewhere' });
      this.questions[q.id] = key;
      run.answers.push({ t, kind: 'QUESTION', text: q.question, robot: q.robot });
      if (q.robot) run.decisions.push({ kind: 'ASK_PERSON', reason: q.question, t, robot: q.robot });
    }
    const open = questions[0] ?? null;
    if (!open) this.questions = {}; // the planner may ask the same words again after an unclear answer
    if (!open && run.answers.at(-1)?.kind === 'QUESTION') run.answers.push({ t, kind: 'ANSWER', text: this.said ?? 'answered elsewhere, or time ran out' });
    this.onquestion(open);

    this.over = OVER.includes(mission.status);
    run.duration = t;
    this.onrun(run);
    if (this.over) this.follow = true;
  }

  // the API alone does not say which robot has a task; the one busy with this mission nearest to it is a fair guess
  guess(task, robots) {
    if (task.status !== 'CLAIMED') return null;
    const busy = robots.filter(r => r.assigned_mission_id === this.id);
    if (busy.length < 2) return busy[0]?.id ?? null;
    const at = task.target_node && this.world.stand(task.target_node);
    return at ? busy.toSorted((a, b) => Math.hypot(a.x - at[0], a.y - at[1]) - Math.hypot(b.x - at[0], b.y - at[1]))[0].id : null;
  }

  async cancel() {
    await api(`missions/${this.id}/cancel`, { text: 'cancel' });
    return 'Cancelling. The robots finish what they hold.';
  }

  async answer(id, text) { this.said = text; await api(`questions/${id}/answer`, { text }); }
}
