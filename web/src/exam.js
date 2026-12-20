// Exam screen. Every interaction goes through tel.emit(); the screen holds no hidden state the events cannot explain.
export class Exam {
  constructor(el, cfg, tel) {
    Object.assign(this, { el, cfg, tel });
    this.qs = cfg.questions;
    this.answers = {}; this.marked = new Set(); this.visited = new Set();
    this.cur = null; this.submitted = false;
    this.deadline = Date.now() + cfg.duration_min * 60000;
  }

  async start() {
    await this.tel.emit('attempt_started', null, { device: /Mobi/i.test(navigator.userAgent) ? 'phone-browser' : 'desktop-browser', ua: navigator.userAgent.slice(0, 80) });
    document.addEventListener('visibilitychange', () => {
      if (this.submitted) return;
      this.tel.emit(document.hidden ? 'app_backgrounded' : 'app_foregrounded', this.cur?.id ?? null);
    });
    window.addEventListener('offline', () => !this.submitted && this.tel.emit('connection_lost'));
    window.addEventListener('online', () => { if (!this.submitted) { this.tel.emit('connection_restored'); this.tel.flush('reconnect'); } });
    this.go(0);
    this.clock = setInterval(() => this.tickClock(), 250);
  }

  q() { return this.cur; }

  go(i) {
    if (this.submitted) return;
    if (this.cur) this.tel.emit('question_left', this.cur.id);
    this.cur = this.qs[i];
    this.visited.add(this.cur.id);
    this.tel.emit('question_entered', this.cur.id);
    this.render();
  }

  idx() { return this.qs.indexOf(this.cur); }

  setAnswer(v) {
    const q = this.cur;
    if (v === '' || v == null) {
      if (this.answers[q.id] === undefined) return;
      delete this.answers[q.id];
      this.tel.emit('answer_cleared', q.id, {});
    } else {
      const prev = this.answers[q.id];
      if (prev === v) return;
      this.answers[q.id] = v;
      this.tel.emit('answer_set', q.id, prev === undefined ? { value: v } : { value: v, prev });
    }
    this.render();
  }

  toggleMark() {
    const id = this.cur.id;
    const on = !this.marked.has(id);
    on ? this.marked.add(id) : this.marked.delete(id);
    this.tel.emit(on ? 'marked_for_review' : 'unmarked', id);
    this.render();
  }

  submit(auto = false) {
    if (this.submitted) return;
    this.tel.emit('question_left', this.cur.id);
    this.submitted = true;
    clearInterval(this.clock);
    const answered = Object.keys(this.answers).length;
    this.tel.emit('attempt_submitted', null, { answered, auto }).then(() => this.tel.flush('submit'));
    this.el.innerHTML = `<main class="home"><h1>Submitted</h1>
      <p class="sub">${answered} of ${this.qs.length} answered${auto ? ' (time ran out)' : ''}. The final telemetry chunk is uploading: watch the Uploads and Server tabs below.</p>
      <p class="muted">Next steps in the full journey (rough-work photos, analysis, feedback) come in later milestones.</p></main>`;
  }

  tickClock() {
    const left = Math.max(0, this.deadline - Date.now());
    const t = this.el.querySelector('#timer');
    if (t) { const s = Math.ceil(left / 1000); t.textContent = `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; t.classList.toggle('low', left < 60000); }
    if (left === 0) this.submit(true);
  }

  render() {
    if (this.submitted) return;
    const q = this.cur, secs = this.cfg.sections;
    const state = (x) => (this.marked.has(x.id) ? 'marked' : this.answers[x.id] !== undefined ? 'answered' : this.visited.has(x.id) ? 'visited' : '');
    const opts = q.type === 'MCQ'
      ? Object.entries(q.options).map(([k, v]) => `<label class="opt ${this.answers[q.id] === k ? 'sel' : ''}"><input type="radio" name="o" value="${k}" ${this.answers[q.id] === k ? 'checked' : ''}> <b>${k}</b> ${v}</label>`).join('')
      : `<label>Your answer <input id="num" inputmode="decimal" value="${this.answers[q.id] ?? ''}" autocomplete="off"></label>`;
    this.el.innerHTML = `
      <header class="bar"><strong>${this.cfg.name}</strong><span id="timer" class="timer">--:--</span>
        <button id="submit" class="danger">Submit test</button></header>
      <nav class="tabs" aria-label="Sections">${secs.map((s) => `<button class="tab ${s === q.section ? 'on' : ''}" data-sec="${s}">${s}</button>`).join('')}</nav>
      <section class="qwrap">
        <div class="palette" aria-label="Question palette">${this.qs.map((x, i) => `<button class="pq ${state(x)} ${x.id === q.id ? 'cur' : ''}" data-i="${i}" title="${x.section}">${i + 1}</button>`).join('')}</div>
        <article class="q"><p class="meta">Question ${this.idx() + 1} of ${this.qs.length} · ${q.section} · ${q.type === 'MCQ' ? 'single correct' : 'numerical'}</p>
          <p class="stem">${q.text}</p><div class="opts">${opts}</div>
          <div class="row"><button id="prev" ${this.idx() === 0 ? 'disabled' : ''}>Previous</button>
            <button id="mark">${this.marked.has(q.id) ? 'Unmark review' : 'Mark for review'}</button>
            <button id="clear">Clear answer</button>
            <button id="next" class="primary" ${this.idx() === this.qs.length - 1 ? 'disabled' : ''}>Next</button></div>
        </article></section>`;
    const $ = (s) => this.el.querySelector(s);
    this.el.querySelectorAll('.pq').forEach((b) => (b.onclick = () => this.go(+b.dataset.i)));
    this.el.querySelectorAll('.tab').forEach((b) => (b.onclick = () => this.go(this.qs.findIndex((x) => x.section === b.dataset.sec))));
    this.el.querySelectorAll('input[name=o]').forEach((r) => (r.onchange = () => this.setAnswer(r.value)));
    const num = $('#num'); if (num) num.onchange = () => this.setAnswer(num.value.trim());
    $('#prev').onclick = () => this.go(this.idx() - 1);
    $('#next').onclick = () => this.go(this.idx() + 1);
    $('#mark').onclick = () => this.toggleMark();
    $('#clear').onclick = () => this.setAnswer('');
    $('#submit').onclick = () => confirm('Submit the test now?') && this.submit();
    this.tickClock();
  }
}
