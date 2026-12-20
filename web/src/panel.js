// Live telemetry panel: On device / Uploads / Server. Open by default.
import { serverView } from './api.js';

const COLOR = {
  attempt_started: 'g', attempt_submitted: 'g', question_entered: 'b', question_left: 'b', answer_set: 'o',
  answer_cleared: 'o', marked_for_review: 'p', unmarked: 'p', app_backgrounded: 'r', app_foregrounded: 'r',
  connection_lost: 'r', connection_restored: 'r', strategy_nudge_shown: 'y', strategy_nudge_followed: 'y',
};
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
const hms = (d) => new Date(d).toLocaleTimeString([], { hour12: false });

export class Panel {
  constructor(el, tel) {
    Object.assign(this, { el, tel });
    this.tab = 'device';
    this.server = null;
    el.innerHTML = `<details class="panel" open><summary>Live telemetry <span id="badge" class="badge"></span></summary>
      <div class="ptabs" role="tablist">
        <button role="tab" data-t="device" class="on">On device</button><button role="tab" data-t="uploads">Uploads</button><button role="tab" data-t="server">Server</button>
        <span id="status" class="muted"></span></div>
      <div id="body" class="pbody" tabindex="0"></div></details>`;
    el.querySelectorAll('.ptabs button').forEach((b) => (b.onclick = () => {
      this.tab = b.dataset.t;
      el.querySelectorAll('.ptabs button').forEach((x) => x.classList.toggle('on', x === b));
      this.draw();
    }));
    ['event', 'uploads'].forEach((n) => tel.addEventListener(n, () => this.draw()));
    tel.addEventListener('tick', () => this.status());
    this.poll();
    this.pollTimer = setInterval(() => this.poll(), 3000);
    this.draw();
  }

  stop() { clearInterval(this.pollTimer); }

  async poll() {
    try { this.server = await serverView(this.tel.attempt_id); this.err = null; } catch (e) { this.err = e.message; }
    this.draw();
  }

  status() {
    const left = Math.max(0, Math.ceil((this.tel.nextUploadAt - Date.now()) / 1000));
    this.el.querySelector('#status').textContent = `next upload in ${left}s · ${this.tel.unuploaded} event(s) not uploaded yet`;
  }

  draw() {
    const t = this.tel, body = this.el.querySelector('#body');
    const dev = t.events.length, srv = this.server?.total_events ?? 0;
    this.el.querySelector('#badge').textContent = `device ${dev} · server ${srv}`;
    this.status();
    if (this.tab === 'device') {
      body.innerHTML = `<table><thead><tr><th>#</th><th>time</th><th>type</th><th>question</th><th class="n">mono_ms</th><th>payload</th></tr></thead><tbody>` +
        [...t.events].reverse().map((e) => `<tr><td>${e.seq_no}</td><td>${hms(e.client_ts)}</td><td><span class="ev ${COLOR[e.type] || ''}">${e.type}</span></td><td>${e.question_id ?? ''}</td><td class="n">${e.mono_ms}</td><td class="muted">${esc(JSON.stringify(e.payload))}</td></tr>`).join('') + '</tbody></table>';
    } else if (this.tab === 'uploads') {
      body.innerHTML = t.uploads.length ? '<ul class="plain">' + t.uploads.map((u) => `<li>chunk ${String(u.from).padStart(6, '0')}–${String(u.to).padStart(6, '0')} (${u.n} events, ${u.reason}) → S3 ${u.status === 'ok' ? `<b class="ok">✓</b> ${(u.bytes / 1024).toFixed(1)} KB, key <code>${u.key}</code>, ${hms(u.at)}` : `<b>${esc(u.status)}</b> (try ${u.tries})`}</li>`).join('') + '</ul>' : '<p class="muted">Nothing uploaded yet. The first chunk goes out when the timer above reaches 0, or at submit.</p>';
    } else {
      const s = this.server;
      body.innerHTML = this.err && !s ? `<p class="muted">Server not reachable: ${esc(this.err)}</p>` :
        `<p class="muted">In the cloud a chunk travels S3, then a queue, then a Lambda, then the database. Expect this tab to trail the device by 20 to 70 seconds after each upload.</p><p>Stored in Postgres: <b>${srv}</b> of <b>${dev}</b> device events ${srv === dev ? '<b class="ok">✓ match</b>' : `<span class="muted">(${dev - srv} waiting for the next chunk)</span>`} · attempt status <b>${s?.status ?? '?'}</b></p>` +
        (s?.chunks.length ? '<p class="muted">chunks received: ' + s.chunks.map((c) => `#${c.chunk_no} (${c.seq_from}–${c.seq_to})`).join(', ') + '</p>' : '') +
        '<table><thead><tr><th>#</th><th>chunk</th><th>type</th><th>question</th><th class="n">mono_ms</th></tr></thead><tbody>' +
        (s?.events ?? []).map((e) => `<tr><td>${e.seq_no}</td><td>${e.chunk_no}</td><td><span class="ev ${COLOR[e.type] || ''}">${e.type}</span></td><td>${e.question_id ?? ''}</td><td class="n">${e.mono_ms}</td></tr>`).join('') + '</tbody></table>';
    }
  }
}
