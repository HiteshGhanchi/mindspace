import { photoLinks, photos, analyse, getConfig } from '../api.js';
import { esc } from '../util.js';

const W = 1008, H = 1344;

// Rotate upright (EXIF), resize to 1008x1344 max, JPEG; plus blur/blank checks like the server's.
export async function prepare(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
  let { width: w, height: h } = bmp;
  const scale = Math.min(1, H / Math.max(w, h), W / Math.min(w, h));   // fit inside 1008x1344, never upscale
  const cw = Math.round(w * scale), ch = Math.round(h * scale);
  const c = document.createElement('canvas'); c.width = cw; c.height = ch;
  c.getContext('2d').drawImage(bmp, 0, 0, cw, ch);
  // quality check on an 800px grayscale copy
  const s = 800 / Math.max(cw, ch), gw = Math.round(cw * Math.min(1, s)), gh = Math.round(ch * Math.min(1, s));
  const g = document.createElement('canvas'); g.width = gw; g.height = gh;
  const gx = g.getContext('2d', { willReadFrequently: true }); gx.drawImage(c, 0, 0, gw, gh);
  const px = gx.getImageData(0, 0, gw, gh).data, gray = new Float32Array(gw * gh);
  let sum = 0; for (let i = 0; i < gray.length; i++) { gray[i] = 0.299 * px[4 * i] + 0.587 * px[4 * i + 1] + 0.114 * px[4 * i + 2]; sum += gray[i]; }
  const mean = sum / gray.length; let vs = 0; for (const v of gray) vs += (v - mean) ** 2;
  const std = Math.sqrt(vs / gray.length);
  let lm = 0, lv = 0, n = 0; const lap = [];
  for (let y = 1; y < gh - 1; y++) for (let x = 1; x < gw - 1; x++) { const i = y * gw + x; const l = gray[i - 1] + gray[i + 1] + gray[i - gw] + gray[i + gw] - 4 * gray[i]; lap.push(l); lm += l; n++; }
  lm /= n; for (const l of lap) lv += (l - lm) ** 2; lv /= n;
  const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.85));
  const problem = std < 8 ? 'This page looks blank.' : lv < 150 ? 'This photo looks blurry.' : null;
  return { blob, problem, url: URL.createObjectURL(blob), size: blob.size };
}

export async function photosPage(ctx, attemptId) {
  const cfg = await getConfig();
  const picked = {};   // qid -> [{blob, url, problem, name}]
  const m = ctx.shell('', 'photos');
  const draw = (serverRows = []) => {
    m.innerHTML = `<h1>Photos of your rough work</h1><p class="sub">Up to 4 photos per question (optional). Photos are turned upright, resized to ${W}x${H} and checked for blur or a blank page before upload. Upload the rough work for a few questions, then analyse.</p>
      ${cfg.questions.map((q) => { const list = picked[q.id] || []; const srv = serverRows.filter((r) => r.question_id === q.id);
        return `<section class="box q-photos"><h3>${q.id} · ${q.section}</h3><p class="muted">${esc(q.text).slice(0, 110)}</p>
          <div class="thumbs">${list.map((p, i) => `<figure class="${p.problem ? 'warn' : ''}"><img src="${p.url}" alt="photo ${i + 1} for ${q.id}"><figcaption>${(p.size / 1024).toFixed(0)} KB${p.problem ? ` · ${p.problem} <button data-retake="${q.id}:${i}" class="link">Retake?</button>` : ''}</figcaption></figure>`).join('')}</div>
          ${list.length < 4 ? `<label class="btn">Add photo<input type="file" accept="image/*" capture="environment" data-q="${q.id}" hidden></label>` : ''}
          ${srv.length ? `<p class="status">${srv.map((r) => `slot ${r.slot}: ${r.status === 'accepted' ? '<b class="ok">uploaded, quality ok</b>' : r.status === 'duplicate' ? '<b class="warn">duplicate photo</b>' : `<b class="bad">rejected (${esc(r.reason || r.quality)})</b>`}`).join(' · ')}</p>` : ''}</section>`; }).join('')}
      <div class="row"><button id="up" class="primary">Upload photos</button><button id="an">Close upload window and analyse</button><span id="msg" class="muted"></span></div>`;
    m.querySelectorAll('input[type=file]').forEach((i) => (i.onchange = async () => {
      const f = i.files[0]; if (!f) return;
      const p = await prepare(f); p.name = f.name; (picked[i.dataset.q] ||= []).push(p); draw(serverRows);
    }));
    m.querySelectorAll('[data-retake]').forEach((b) => (b.onclick = () => { const [q, i] = b.dataset.retake.split(':'); picked[q].splice(+i, 1); draw(serverRows); }));
    m.querySelector('#up').onclick = () => upload();
    m.querySelector('#an').onclick = () => run();
  };
  let rows = [];
  async function upload() {
    const msg = m.querySelector('#msg'); const items = Object.entries(picked).filter(([, l]) => l.length).map(([question_id, l]) => ({ question_id, count: l.length }));
    if (!items.length) { msg.textContent = 'Add at least one photo first.'; return; }
    msg.textContent = 'Uploading...';
    const { links } = await photoLinks(attemptId, items);
    for (const l of links) { const p = picked[l.question_id][l.slot - 1]; const r = await fetch(l.url, { method: 'PUT', body: p.blob, headers: { 'content-type': 'image/jpeg' } }); if (!r.ok) throw new Error('upload failed ' + r.status); }
    msg.textContent = 'Uploaded. Checking quality on the server...';
    for (let i = 0; i < 10; i++) { await new Promise((r) => setTimeout(r, 1500)); rows = (await photos(attemptId)).photos; if (rows.length >= links.length) break; }
    draw(rows); m.querySelector('#msg').textContent = 'Done. You can add more or analyse.';
  }
  async function run() {
    const msg = m.querySelector('#msg'); msg.textContent = 'Starting analysis...';
    try { await analyse(attemptId); ctx.go(`#/progress/${attemptId}`); }
    catch (e) { msg.textContent = e.status === 409 ? 'Telemetry is still arriving; wait a few seconds and try again.' : e.status === 401 ? 'Access code needed.' : e.message; }
  }
  draw();
}
