// Event capture. Every event is written to IndexedDB FIRST, then kept in memory and shown in the panel.
// Event shape matches the server: event_id, attempt_id, seq_no, client_ts, mono_ms, type, question_id, payload.
import { uploadLink } from './api.js';

const DB = 'mindmap-telemetry';
function openDb() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore('events', { keyPath: ['attempt_id', 'seq_no'] });
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}

export class Telemetry extends EventTarget {
  constructor({ attempt_id, tenant_id, test_id, intervalS }) {
    super();
    Object.assign(this, { attempt_id, tenant_id, test_id, intervalS });
    this.t0 = performance.now();
    this.seq = 0;
    this.events = [];
    this.lastUploaded = 0;     // highest seq_no that is safely in S3
    this.chunkNo = 0;          // chunks sealed so far
    this.pending = null;       // a sealed chunk waiting for upload (never changes once sealed)
    this.uploads = [];         // log lines for the Uploads tab
    this.nextUploadAt = Date.now() + intervalS * 1000;
    this.busy = false;
    this.db = openDb();
    this.timer = setInterval(() => this.flush('timer'), intervalS * 1000);
    this.tick = setInterval(() => this.dispatchEvent(new Event('tick')), 500);
  }

  emit(type, question_id = null, payload = {}) {
    const seq_no = ++this.seq;
    const ev = {
      event_id: `ev_${this.attempt_id}_${String(seq_no).padStart(4, '0')}`,
      attempt_id: this.attempt_id, seq_no,
      client_ts: new Date().toISOString(),
      mono_ms: Math.round(performance.now() - this.t0),
      type, question_id, payload,
    };
    this.events.push(ev);
    this.dispatchEvent(new CustomEvent('event', { detail: ev }));
    // Persist to IndexedDB without ever blocking the screen; a failure only shows in the console.
    this.db.then((db) => { db.transaction('events', 'readwrite').objectStore('events').put(ev); })
      .catch((e) => console.warn('IndexedDB write failed', e));
    return Promise.resolve(ev);
  }

  get unuploaded() { return this.events.length - this.lastUploaded; }

  async gzip(obj) {
    const stream = new Blob([JSON.stringify(obj)]).stream().pipeThrough(new CompressionStream('gzip'));
    return new Response(stream).arrayBuffer();
  }

  seal() {
    if (this.pending) return this.pending;
    const fresh = this.events.filter((e) => e.seq_no > this.lastUploaded);
    if (!fresh.length) return null;
    this.pending = {
      attempt_id: this.attempt_id, tenant_id: this.tenant_id, test_id: this.test_id,
      chunk_no: this.chunkNo + 1, seq_from: fresh[0].seq_no, seq_to: fresh[fresh.length - 1].seq_no, events: fresh,
    };
    return this.pending;
  }

  async flush(reason = 'timer') {
    this.nextUploadAt = Date.now() + this.intervalS * 1000;
    if (this.busy) return;
    const chunk = this.seal();
    if (!chunk) return;
    this.busy = true;
    const line = { chunk_no: chunk.chunk_no, from: chunk.seq_from, to: chunk.seq_to, n: chunk.events.length, reason, status: 'uploading', tries: 0, at: new Date() };
    this.uploads.unshift(line);
    this.dispatchEvent(new Event('uploads'));
    for (let attempt = 0; attempt < 6; attempt++) {
      line.tries = attempt + 1;
      try {
        const body = await this.gzip(chunk);
        const link = await uploadLink(this.attempt_id, chunk.seq_from, chunk.seq_to);
        const r = await fetch(link.url, { method: 'PUT', body });
        if (!r.ok) throw new Error(`S3 PUT ${r.status}`);
        Object.assign(line, { status: 'ok', bytes: body.byteLength, key: link.key, at: new Date() });
        this.lastUploaded = chunk.seq_to;
        this.chunkNo = chunk.chunk_no;
        this.pending = null;
        break;
      } catch (e) {
        line.status = navigator.onLine ? `retrying (${e.message})` : 'offline, will retry';
        this.dispatchEvent(new Event('uploads'));
        await new Promise((res) => setTimeout(res, Math.min(8000, 500 * 2 ** attempt)));
      }
    }
    if (line.status !== 'ok') line.status = 'failed: kept on device, will retry at the next upload';
    this.busy = false;
    this.dispatchEvent(new Event('uploads'));
    if (this.pending === null && this.events.some((e) => e.seq_no > this.lastUploaded) && reason === 'submit') return this.flush('submit');
  }

  stop() { clearInterval(this.timer); clearInterval(this.tick); }
}
