export const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
export const chip = (st) => `<span class="chip ${esc(st)}">${esc(st)}</span>`;
export const yn = (v) => v === null || v === undefined ? '<span class="muted">not judged yet</span>' : `<span class="chip ${v ? 'yes' : 'no'}">${v ? 'yes' : 'no'}</span>`;
export const mins = (s) => (s == null ? '-' : (s / 60).toFixed(1));
export function table(caption, head, rows, cls = '') {
  return `<div class="tw" role="region" aria-label="${esc(caption)}" tabindex="0"><table class="${cls}"><caption>${esc(caption)}</caption><thead><tr>${head.map((h) => `<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows.join('') || `<tr><td colspan="${head.length}" class="muted">Nothing here.</td></tr>`}</tbody></table></div>`;
}
export function bar(items, total) {   // items: [{label, min}]
  return `<div class="tbar" role="img" aria-label="${items.map((i) => `${i.label} ${i.min} min`).join(', ')}">${items.map((i, k) => `<div class="seg${k}" style="flex:${i.min}">${esc(i.label)} ${i.min}</div>`).join('')}</div>`;
}
export function spark(points, w = 120, h = 28) {
  const n = points.length, pad = 4, xs = points.map((_, i) => pad + i * (w - 2 * pad) / Math.max(1, n - 1));
  const ys = points.map((p) => (p == null ? null : h - pad - p * (h - 2 * pad)));
  const segs = []; let cur = [];
  xs.forEach((x, i) => { if (ys[i] == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push([x, ys[i]]); });
  if (cur.length) segs.push(cur);
  const lines = segs.filter((s) => s.length > 1).map((s) => `<polyline points="${s.map((p) => p.map((v) => v.toFixed(1)).join(',')).join(' ')}" fill="none" stroke="var(--ac)" stroke-width="2"/>`).join('');
  const dots = xs.map((x, i) => (ys[i] == null ? '' : `<circle cx="${x.toFixed(1)}" cy="${ys[i].toFixed(1)}" r="2.5" fill="var(--ac)"/>`)).join('');
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="mastery per test: ${points.map((p) => (p == null ? 'n/a' : p)).join(', ')}">${lines}${dots}</svg>`;
}
