import { attempt, card } from '../api.js';
import { esc, chip, yn, mins, table } from '../util.js';

export async function feedbackPage(ctx, id) {
  const d = await attempt(id);
  const t = d.totals, ins = d.insight;
  const sink = (s) => `<tr><th scope="row"><a href="#/card/${id}/${s.q}">${s.q}</a></th><td>${esc(s.line.split(': ').slice(1).join(': '))} <span class="muted">(${esc(s.diagnosis)}${s.photo ? ', rough work checked' : ''})</span></td><td class="num">${mins(s.time_s)} min</td><td class="num">${mins(s.median_s)} min</td><td class="num save">${s.saveable} min</td></tr>`;
  ctx.shell(`<h1>${esc(d.test)} feedback for ${esc(d.student)}</h1><p class="sub">${esc(d.persona)} · attempt ${d.attempt_id} · ${d.kind}, ${d.duration} min</p>
  <div class="cards"><div class="card"><div class="n">${t.marks}<span class="muted">/${t.max_marks}</span></div><div class="l">marks</div></div>
    <div class="card"><div class="n">${t.correct}<span class="muted">/${t.attempted}</span></div><div class="l">correct of attempted</div></div>
    <div class="card"><div class="n save">${t.saveable_min} min</div><div class="l">saveable (computed by code)</div></div>
    <div class="card"><div class="n">${d.behaviour.unused_min} min</div><div class="l">left unused</div></div></div>
  ${ins ? `<section class="box"><h2>What to know</h2><p class="headline">${esc(ins.headline)}</p>
    <ul class="plain">${ins.findings.map((f) => `<li><span class="chip info">${esc(f.type.replace('_', ' '))}</span> ${esc(f.text)} ${f.impact_min ? `<span class="save">${f.impact_min} min</span>` : ''} <span class="muted">· evidence ${f.evidence.join(', ')}</span></li>`).join('')}</ul>
    <h3>Do next</h3><ol>${ins.actions.map((a) => `<li><strong>${esc(a.action_id.replace('_', ' '))}</strong> on ${esc(a.target.replace('_', ' '))} <span class="muted">- ${esc(a.help)}</span></li>`).join('')}</ol>
    <p class="muted">Written by ${esc(ins.source)}; numbers and references re-checked by code: ${chip(ins.verified ? 'yes' : 'no').replace('>yes<', '>verified<').replace('>no<', '>not verified<')}</p></section>` : ''}
  <h2>Sections</h2>${table('Accuracy and time per section, against the class', ['Section', 'Order taken', 'Correct', 'Accuracy', 'Class', 'Time (min)', 'Typical (min)', 'Saveable (min)'],
    Object.entries(d.sections).map(([n, s]) => `<tr><th scope="row">${esc(n)}</th><td class="num">${d.behaviour.nav_sections.indexOf(n) + 1 || '-'}</td><td class="num">${s.correct}/${s.attempted}</td><td class="num">${s.accuracy_pct}%</td><td class="num">${s.class_acc_pct}%</td><td class="num">${s.time_min}</td><td class="num">${s.typical_min}</td><td class="num">${s.over_min >= 1 ? `<span class="save">${s.over_min}</span>` : s.over_min}</td></tr>`))}
  <h2>Time sinks</h2>${table('Where the minutes went; click a question for its card, ruling and photos', ['Question', 'What happened', 'Your time', 'Class median', 'Saveable'], d.time_sinks.map(sink))}
  <h2>Conceptual mistakes</h2>${table('Wrong answers and what caused them', ['Question', 'Concept', 'Cause', 'Detail'],
    d.mistakes.map((m) => `<tr><th scope="row"><a href="#/card/${id}/${m.q}">${m.q}</a></th><td>${esc(m.concept)}</td><td>${esc(m.diagnosis)}</td><td>${esc(m.line.split(': ').slice(1).join(': '))}${m.ignored ? ` <span class="chip info" title="${esc(m.ignored)}">AI part ignored</span>` : ''}</td></tr>`))}
  ${d.plan_check ? `<h2>Your plan vs what you did</h2><section class="box"><p>${chip(d.plan_check.followed ? 'yes' : 'no').replace('>yes<', '>plan followed<').replace('>no<', '>plan not followed<')}
    <span class="muted">section order ${esc(d.plan_check.order.join(' → '))} · cap ${d.plan_check.cap_min} min · longest question ${d.plan_check.max_question_min} min</span></p>
    <ul class="plain">${d.plan_check.parts.map((p) => `<li>${esc(p.part)}: ${yn(p.ok)}</li>`).join('')}</ul>
    ${d.plan_check.profile_rows.length ? `<p class="muted">Recorded on your profile: ${d.plan_check.profile_rows.map((r) => `${esc(r.row.replace(/_/g, ' '))} (${esc(r.action.replace(':', ' on '))}) → ${r.followed ? 'followed' : 'not followed'}`).join('; ')}</p>` : ''}</section>` : ''}
  <h2>Over time</h2><p class="muted">Profile rows that changed at this test. <a href="#/profile/${d.student_id}">Full timeline</a></p>
  ${table('Rows that changed this test', ['Row', 'Kind', 'Was', 'Now', 'Times seen', 'Last fix tried'], d.over_time.map((r) => `<tr><th scope="row">${esc(r.name)}</th><td>${r.kind}</td><td>${chip(r.was)}</td><td>${chip(r.status)}</td><td class="num">${r.seen}</td><td>${r.fix ? `${esc(r.fix.replace(':', ' on ').replace('_', ' '))}: ${yn(r.followed)}` : '<span class="muted">none yet</span>'}</td></tr>`))}
  ${ins ? `<details><summary>The exact prompt behind this insight (${ins.prompt_tokens} tokens)</summary><pre>${esc(ins.prompt_text)}</pre></details>` : ''}`, 'feedback');
}

export async function cardPage(ctx, id, q) {
  const c = await card(id, q), r = c.ruling, k = c.card;
  ctx.shell(`<p><a href="#/feedback/${id}">← Back to feedback</a></p><h1>${q}: ${esc(c.diagnosis)}</h1><p class="sub">${esc(c.section)} · ${esc(c.concept.replace('_', ' '))}</p>
  <section class="box"><p class="headline">${esc(k.line)}</p><p>${esc(c.stem)}</p><p class="muted">Answer key ${esc(c.answer_key)} · status ${esc(k.status)} · ${mins(k.time_s)} min vs class median ${mins(k.class_median_s)} min</p></section>
  <div class="grid2"><section class="box"><h2>Labels used (code)</h2><ul class="plain">${(c.triage?.labels || []).map((l) => `<li>${esc(l)}</li>`).join('') || '<li class="muted">none</li>'}</ul>
    <p class="muted">time ratio ${c.triage?.time_ratio ?? '-'}x · ${esc(c.triage?.speed_bucket || '-')} · saveable ${c.minutes_saveable} min</p></section>
  <section class="box"><h2>AI ruling on the rough work</h2>${r ? `<p><b>${esc(r.approach_id)}</b> ${r.matches_specified ? '(the specified approach)' : ''} · error: ${esc(r.error_type)}${r.error_step ? ` at step ${r.error_step}` : ''} · confidence ${r.confidence} · ${esc(r.model)}${r.retried ? ' (retried on Sonnet)' : ''}</p>
    ${k.ignored_ai ? `<p class="bad">Ignored by the guardrails: ${esc(k.ignored_ai)}</p>` : ''}<p class="muted">Failed checks: ${(k.ai?.failed_checks || []).map(esc).join(', ') || 'none'}</p>` : '<p class="muted">No AI ruling for this question (no photo, or nothing worth ruling on).</p>'}</section></div>
  <h2>Rough work</h2><div class="thumbs big">${c.photos.map((p) => `<figure><img src="${p.url}" alt="rough work, photo ${p.slot}"><figcaption>${p.real ? 'real handwritten photo' : 'placeholder or your upload'}</figcaption></figure>`).join('') || '<p class="muted">No accepted photo.</p>'}</div>`, 'feedback');
}
