export const API = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000';
const KEY = 'mindmap-code';
export const getCode = () => sessionStorage.getItem(KEY) || '';
export const setCode = (c) => sessionStorage.setItem(KEY, c);

async function call(path, opts = {}) {
  const r = await fetch(API + path, { ...opts, headers: { 'content-type': 'application/json', 'x-demo-code': getCode(), ...(opts.headers || {}) } });
  if (!r.ok) { const e = new Error(`${path} -> ${r.status}`); e.status = r.status; throw e; }
  return r.json();
}
const post = (p, body = {}) => call(p, { method: 'POST', body: JSON.stringify(body) });

export const auth = (code) => post('/api/auth', { code });
export const getConfig = () => call('/api/exam/config');
export const students = () => call('/api/students');
export const startAttempt = (name, coach) => post('/api/exam/start', { name, coach });
export const uploadLink = (attempt_id, seq_from, seq_to) => post('/v1/upload-link', { attempt_id, seq_from, seq_to });
export const serverView = (id) => call(`/api/exam/${id}/server`);
export const photoLinks = (id, items) => post(`/api/exam/${id}/photo-links`, { items });
export const photos = (id) => call(`/api/exam/${id}/photos`);
export const analyse = (id) => post(`/api/exam/${id}/analyse`);
export const progress = (id) => call(`/api/exam/${id}/progress`);
export const attempt = (id) => call(`/api/attempt/${id}`);
export const card = (id, q) => call(`/api/attempt/${id}/card/${q}`);
export const profile = (sid) => call(`/api/profile/${sid}`);
export const strategy = (sid, t) => call(`/api/strategy/${sid}/${t}`);
export const how = () => call('/api/howitworks');
export const plan = (id) => call(`/api/exam/${id}/plan`);
