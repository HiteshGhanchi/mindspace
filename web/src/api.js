export const API = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000';

async function j(path, opts) {
  const r = await fetch(API + path, opts);
  if (!r.ok) throw new Error(`${path} -> ${r.status}`);
  return r.json();
}
export const getConfig = () => j('/api/exam/config');
export const startAttempt = (name) => j('/api/exam/start', {
  method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ name }) });
export const uploadLink = (attempt_id, seq_from, seq_to) => j('/v1/upload-link', {
  method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ attempt_id, seq_from, seq_to }) });
export const serverView = (attempt_id) => j(`/api/exam/${attempt_id}/server`);
