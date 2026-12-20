import { progress } from '../api.js';
import { esc } from '../util.js';

const NAMES = { s1_facts: 'S1 Question facts', s2_class_stats: 'S2 Class stats (barrier)', s3_triage: 'S3 Triage', s4_ruling: 'S4 AI ruling on rough work',
  s5_approach: 'S5 Approach timing (barrier)', s6_cards: 'S6 Question cards', l2_summary: 'Layer 2 test summary', l2_insight: 'Layer 2 AI insight',
  l3_profile: 'Layer 3 profile update', strategy: 'Pre-exam strategy (AI 3)' };

export async function progressPage(ctx, id) {
  const m = ctx.shell('<h1>Analysing your attempt</h1><p class="sub">Each stage runs in order; barrier stages wait for the one before. This is the pipeline view (production: a Step Functions execution).</p><div id="ex"></div><ol id="st" class="stages"></ol><p id="end"></p>', 'progress');
  let stop = false; ctx.set(() => (stop = true));
  const tick = async () => {
    if (stop) return;
    const p = await progress(id);
    m.querySelector('#st').innerHTML = p.stages.map((s) => `<li class="stage ${s.status}"><span class="dot" aria-hidden="true"></span><b>${NAMES[s.stage] || s.stage}</b> <span class="muted">${s.status}</span><div class="muted">${esc(s.detail || '')}</div></li>`).join('');
    const ex = p.execution ? `<p class="muted">Pipeline run (AWS Step Functions): <b>${esc(p.execution.status)}</b> · <a href="${esc(p.execution.console_url)}" target="_blank" rel="noopener">open the execution graph in the AWS console</a> (needs access to the AWS account)</p>` : '';
    m.querySelector('#ex').innerHTML = ex;
    if (p.finished) { m.querySelector('#end').innerHTML = `<a class="btn primary" href="#/feedback/${id}">See your feedback</a> <a class="btn" href="#/plan/${ctx.state.session?.student_id}/GT4">Your next exam plan</a>`; return; }
    if (p.failed) { m.querySelector('#end').innerHTML = '<span class="bad">A stage failed; see the detail above.</span>'; return; }
    setTimeout(tick, 1000);
  };
  tick();
}
