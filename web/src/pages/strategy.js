import { strategy } from '../api.js';
import { esc, table, bar, yn } from '../util.js';

export async function strategyPage(ctx, sid, test) {
  const d = await strategy(sid, test);
  const c = d.chosen, p = d.plan;
  const boxes = c.section_order.map((s) => ({ label: s, min: c.time_box_min[s] }));
  if (c.endgame === 'review5') boxes.push({ label: 'Review', min: 5 });
  const SEG = ['Physics', 'Maths', 'Chemistry'];
  ctx.shell(`<h1>Your plan for ${esc(d.test_id)}</h1><p class="sub">${esc(d.test)} · ${d.duration} min · +4 / −1 · generated ${esc(d.generated)} by ${esc(d.model)} · for ${esc(d.student)}. ${['s_1042', 's_2077', 's_3110'].map((s) => `<a href="#/plan/${s}/${d.test_id}">${s}</a>`).join(' · ')}</p>
  <h2>Section order</h2><div class="grid3">${d.section_cards.map((s) => `<section class="box"><div class="big">${s.n}</div><h3>${esc(s.section)}</h3><p>${esc(s.reason)}</p><p class="muted">accuracy ${s.acc}% vs class ${s.class_acc}%</p></section>`).join('')}</div>
  <h2>Time boxes</h2>${bar(boxes)}<p class="muted">${boxes.reduce((a, b) => a + b.min, 0)} of ${d.duration} min planned. Per-question cap: <strong>${c.per_question_cap_min} min</strong>.</p>
  ${d.spent.length ? `<p class="muted">What you actually spent in the last ${d.spent.length} tests:</p>${d.spent.map((t) => `<div class="spent"><span>${esc(t.test)}</span>${bar(Object.entries(t.minutes).map(([k, v]) => ({ label: k, min: v })))}</div>`).join('')}` : ''}
  <h2>Question selection rules</h2><ul class="plain">${d.rule_reasons.map((r, i) => `<li><strong>${esc(r.id.replace(/_/g, ' '))}</strong> <span class="muted">${esc(d.rules.find((x) => x.id === r.id)?.help || '')}</span>${r.why ? `<br><span class="because">because ${esc(r.why)}</span>` : ''}</li>`).join('')}</ul>
  <h2>Watch for</h2>${table('Weak concepts in this test, with a tip from the approach list', ['Concept', 'Question', 'Mastery', 'Tip'], d.watch_for.map((w) => `<tr><th scope="row">${esc(w.concept)}</th><td>${esc(w.question || '-')}</td><td class="num">${w.mastery}</td><td>${esc(w.tip)}</td></tr>`))}
  <h2>What changed since the last plan</h2>${d.previous_plan ? `<section class="box"><p><strong>Your plan for ${esc(d.previous_plan.test)}</strong> ${yn(d.previous_plan.followed)}</p><ul class="plain">${d.previous_plan.parts.map((p) => `<li>${esc(p.part)}: ${yn(p.ok)}</li>`).join('')}</ul><p class="muted">This plan responds with the rules above.</p></section>` : ''}${d.last_judged.length ? `<ul class="plain">${d.last_judged.map((j) => `<li>${esc(j.action.replace(':', ' on ').replace(/_/g, ' '))}: ${yn(j.followed)}</li>`).join('')}</ul><p class="muted">This plan responds with the rules above.</p>` : '<p class="muted">No earlier plan to compare with yet. After this test, code checks the plan against what happened and records it here.</p>'}
  <h2>Why this plan</h2><ul>${d.why.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>
  <h2>Expected impact</h2>${table('Candidate plans scored by code; the chosen one is highlighted', ['Plan', 'Order', 'Boxes (min)', 'Cap', 'Endgame', 'Expected marks'], d.candidates.map((x) => `<tr class="${x.id === c.chosen ? 'hl' : ''}"><th scope="row">${x.id}${x.id === c.chosen ? ' ✓' : ''}</th><td>${x.order.join(' → ')}</td><td>${x.order.map((s) => x.box[s]).join(' / ')}</td><td class="num">${x.cap_min}</td><td>${x.endgame === 'review5' ? 'review last 5' : 'none'}</td><td class="num">${x.score}</td></tr>`))}
  <details><summary>How this plan was made: prompt (${d.prompt_tokens} tokens of ${d.budget}), code checks</summary><ul class="check">${d.validation.map((v) => `<li class="${v.ok ? '' : 'fail'}">${esc(v.check)}${v.detail ? ` <span class="muted">(${esc(v.detail)})</span>` : ''}</li>`).join('')}</ul><pre>${esc(d.prompt)}</pre><p class="muted">The AI chose among the candidates, adjusted by at most 10% and explained; code validated every field.</p></details>`, 'plan');
}
