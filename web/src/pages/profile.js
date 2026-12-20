import { profile } from '../api.js';
import { esc, chip, yn, table, spark } from '../util.js';

export async function profilePage(ctx, sid) {
  const d = await profile(sid);
  const cells = (r) => r.series.map((s) => `<td>${s ? `${chip(s.st)}${s.seen ? ` <span class="muted">${s.seen}x</span>` : ''}` : '<span class="muted">-</span>'}</td>`).join('');
  const head = (first) => [first, ...d.tests.map((t) => t.test_id)];
  ctx.shell(`<h1>Profile timeline: ${esc(d.student)}</h1><p class="sub">${esc(d.persona)} · one fixed-size record, updated test by test. ${['s_1042', 's_2077', 's_3110'].map((s) => `<a href="#/profile/${s}">${s}</a>`).join(' · ')}</p>
  <div class="cards">${d.sizes.map((z) => `<div class="card"><div class="n">${z.rows} rows</div><div class="l">after ${esc(z.test)} · ${z.bytes} bytes</div></div>`).join('')}</div>
  <h2>Behaviour traits</h2>${table('Status after each test (times seen so far)', head('Trait'), d.traits.map((r) => `<tr><th scope="row">${esc(r.name)}</th>${cells(r)}</tr>`))}
  <h2>Skills</h2>${table('Status after each test', head('Skill'), d.skills.map((r) => `<tr><th scope="row">${esc(r.name)}</th>${cells(r)}</tr>`))}
  <h2>Actions and whether they were followed</h2>${table('Each action is judged on the next test that can show it', ['Judged at', 'Action', 'Row', 'Followed?'],
    d.judged.map((j) => `<tr><th scope="row">${esc(j.test)}</th><td>${esc(j.action.replace(':', ' on ').replace('_', ' '))}</td><td>${esc(j.row.replace('_', ' '))}</td><td>${yn(j.followed)}</td></tr>`))}
  <h2>Concept mastery</h2>${table('Concepts that were ever a problem: line = mastery 0 to 1; chips = status', ['Concept', 'Mastery', ...d.tests.map((t) => t.test_id)], d.concepts.map((r) => `<tr><th scope="row">${esc(r.name)}</th><td>${spark(r.points)}</td>${cells(r)}</tr>`))}
  <h2>Headlines</h2><ul class="plain">${d.headlines.map((h) => `<li><strong>${esc(h.test)}</strong> ${esc(h.headline || '')}</li>`).join('')}</ul>`, 'profile');
}
